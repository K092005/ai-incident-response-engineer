"""P15 project-wise incident management: creation from real anomalies, correlation,
duplicate prevention, scope/isolation, lifecycle, approval, investigation, RCA view,
reports. Needs the case store (real RCAEval cases); skipped without it."""
import time

import pytest

from aiops import config
from auth_helpers import ENGINEER, VIEWER, ensure_user, sign_in

pytestmark = pytest.mark.skipif(not any(config.CASE_STORE.glob("*/meta.json")), reason="case store not built")

OUTSIDER = "incident.outsider@test.local"
CASE_TT = "RE2-TT__ts-auth-service_delay__2"       # metrics + logs + traces
CASE_RE1 = "RE1-TT__ts-auth-service_cpu__4"        # metrics only


def _variant(variant, app):
    from aiops.auth.service import get_user
    from aiops.db.session import session_scope
    from aiops.projects import service as svc
    from aiops.projects.__main__ import _as_user
    ensure_user(ENGINEER, "engineer")
    with session_scope() as s:
        p = svc.find_variant_project(s, variant)
        if p is not None:
            if p.deleted_at:
                p.deleted_at, p.name_key = None, p.name.lower()
            return p.id
        p = svc.create_variant_project(s, _as_user(get_user(s, ENGINEER)), variant, app, {
            "name": f"{variant} incidents test", "description": "d", "category": "Dataset variant", "start_date": "2026-01-01"})
        p.modalities = ["metrics"] if variant.startswith("RE1") else ["metrics", "logs", "traces"]
        return p.id


@pytest.fixture(scope="module")
def setup():
    from fastapi.testclient import TestClient
    from aiops.api.main import app
    tt, re1 = _variant("RE2-TT", "train-ticket"), _variant("RE1-TT", "train-ticket")
    c = sign_in(TestClient(app), ENGINEER)
    a = c.post(f"/api/projects/{tt}/analysis/cases/{CASE_TT}/replay")
    b = c.post(f"/api/projects/{re1}/analysis/cases/{CASE_RE1}/replay")
    assert a.status_code == 200 and b.status_code == 200, (a.text, b.text)
    return {"TT": tt, "RE1": re1, "tt_ids": a.json()["incident_ids"], "re1_ids": b.json()["incident_ids"]}


@pytest.fixture
def eng(make_client):
    return make_client("engineer")


@pytest.fixture
def outsider(make_client):
    ensure_user(OUTSIDER, "engineer")
    return sign_in(make_client(), OUTSIDER)


def _investigated(eng, pid):
    items = eng.get("/api/incidents", params={"project_id": pid, "limit": 1000}).json()
    inv = [i for i in items if i["recommendation"]]
    assert inv, items
    return inv[0]


# ------------------------------------------------------------------ creation, correlation, duplicates
def test_incidents_come_from_real_anomalies(eng, setup):
    d = eng.get(f"/api/incidents/{setup['tt_ids'][0]}").json()
    assert d["project_id"] == setup["TT"] and d["dataset_variant"] == "RE2-TT" and d["project_kind"] == "dataset_variant"
    assert d["events"] and all(e["score"] > 0 and e["service"] and e["signal_type"] in ("metric", "log", "trace") for e in d["events"])
    assert d["n_raw_alerts"] >= d["n_events"] == len(d["events"])          # correlated + de-duplicated
    assert set(d["affected_services"]) <= {e["service"] for e in d["events"]} | set(d["affected_services"])
    assert d["title"] and d["status"] in ("OPEN", "INVESTIGATING", "ROOT_CAUSE_IDENTIFIED", "AWAITING_APPROVAL")
    obs = d["description"]["observed"]
    assert obs and any("first anomaly" in o["text"].lower() for o in obs) and d["description"]["inferred"]


def test_replaying_a_case_again_creates_no_duplicates(eng, setup):
    before = eng.get("/api/incidents", params={"project_id": setup["TT"], "limit": 1000}).json()
    r = eng.post(f"/api/projects/{setup['TT']}/analysis/cases/{CASE_TT}/replay")
    after = eng.get("/api/incidents", params={"project_id": setup["TT"], "limit": 1000}).json()
    assert r.status_code == 200 and sorted(r.json()["incident_ids"]) == sorted(setup["tt_ids"])
    assert len(after) == len(before)
    audit = eng.get(f"/api/incidents/{setup['tt_ids'][0]}").json()["audit"]
    assert any(a["action"] == "duplicate_suppressed" for a in audit)


def test_low_risk_recommendation_does_not_claim_to_await_approval(eng, setup):
    for i in eng.get("/api/incidents", params={"project_id": setup["TT"], "limit": 1000}).json():
        if not i["recommendation"]:
            continue
        d = eng.get(f"/api/incidents/{i['id']}").json()
        rec = d["recommendations"][-1]
        if i["status"] == "AWAITING_APPROVAL":
            assert rec["approval_required"]
        if not rec["approval_required"]:
            assert i["status"] != "AWAITING_APPROVAL"


# ------------------------------------------------------------------ listing, filters, scope
def test_global_list_shows_project_identity_and_filters(eng, setup):
    r = eng.get("/api/incidents", params={"limit": 1000})
    items = r.json()
    assert int(r.headers["X-Total-Count"]) == len(items)
    ids = {i["id"] for i in items}
    assert set(setup["tt_ids"]) <= ids and set(setup["re1_ids"]) <= ids
    assert all(i["project_name"] and i["project_kind"] in ("original", "dataset_variant") for i in items)
    fam = eng.get("/api/incidents", params={"family": "RE1", "limit": 1000}).json()
    assert fam and all(i["dataset_family"] == "RE1" for i in fam) and not set(setup["tt_ids"]) & {i["id"] for i in fam}
    var = eng.get("/api/incidents", params={"variant": "RE2-TT", "limit": 1000}).json()
    assert {i["id"] for i in var} >= set(setup["tt_ids"]) and all(i["dataset_variant"] == "RE2-TT" for i in var)
    crit = eng.get("/api/incidents", params={"severity": "critical", "limit": 1000}).json()
    assert all(i["severity"] == "critical" for i in crit)
    svc = eng.get("/api/incidents", params={"service": "ts-auth-service", "limit": 1000}).json()
    assert all("ts-auth-service" in i["affected_services"] or (i["top_candidate"] or {}).get("service") == "ts-auth-service" for i in svc)
    old = eng.get("/api/incidents", params={"date_to": "2000-01-01"}).json()
    assert old == []
    page1 = eng.get("/api/incidents", params={"limit": 1, "offset": 0}).json()
    page2 = eng.get("/api/incidents", params={"limit": 1, "offset": 1}).json()
    assert len(page1) == 1 and page1 != page2
    q = eng.get("/api/incidents", params={"q": setup["tt_ids"][0]}).json()
    assert [i["id"] for i in q] == [setup["tt_ids"][0]]


def test_project_lists_and_stats_are_isolated(eng, setup):
    tt = {i["id"] for i in eng.get("/api/incidents", params={"project_id": setup["TT"], "limit": 1000}).json()}
    re1 = {i["id"] for i in eng.get("/api/incidents", params={"project_id": setup["RE1"], "limit": 1000}).json()}
    orig = {i["id"] for i in eng.get("/api/incidents", params={"project_id": "original", "limit": 1000}).json()}
    assert tt and re1 and not (tt & re1) and not (tt & orig) and not (re1 & orig)
    st = eng.get("/api/incidents/stats", params={"project_id": setup["TT"]}).json()
    assert st["total"] == len(tt) and st["critical"] + st["warning"] + st["info"] == len(tt)
    assert sum(st["by_status"].values()) == len(tt)


def test_empty_project_has_no_incidents(eng):
    pid = _variant("RE3-OB", "online-boutique")
    from aiops.db.models import IncidentRow
    from aiops.db.session import session_scope
    with session_scope() as s:
        n = s.query(IncidentRow).filter(IncidentRow.project_id == pid).count()
    items = eng.get("/api/incidents", params={"project_id": pid}).json()
    assert len(items) == n
    if n == 0:
        assert items == [] and eng.get("/api/incidents/stats", params={"project_id": pid}).json()["total"] == 0


def test_general_project_has_no_incident_pipeline(eng):
    pid = eng.post("/api/projects", json={"name": f"G {time.time_ns()}", "description": "d", "category": "c",
                                          "start_date": "2026-01-01"}).json()["id"]
    assert eng.get("/api/incidents", params={"project_id": pid}).status_code == 409


@pytest.mark.parametrize("path,status", [("/api/incidents/INC-doesnotexist", 404), ("/api/incidents/bad..id", 422),
                                         ("/api/incidents?project_id=PRJ-0000000000", 404),
                                         ("/api/incidents?project_id=notaproject", 422),
                                         ("/api/incidents?status=DONE", 422), ("/api/incidents?severity=high", 422),
                                         ("/api/incidents?variant=re1-ob", 422)])
def test_invalid_ids_and_filters(eng, path, status):
    assert eng.get(path).status_code == status


# ------------------------------------------------------------------ cross-project access
def test_outsider_cannot_see_or_change_project_incidents(outsider, setup):
    iid = setup["tt_ids"][0]
    for path in (f"/api/incidents/{iid}", f"/api/incidents/{iid}/lifecycle", f"/api/incidents/{iid}/rca",
                 f"/api/incidents/{iid}/anomalies", f"/api/incidents/{iid}/investigations", f"/api/incidents/{iid}/graph",
                 f"/api/projects/{setup['TT']}/report", f"/api/projects/{setup['TT']}/incident-views/rca"):
        r = outsider.get(path)
        assert r.status_code == 404 and "RE2-TT" not in r.text, path
    for path, body in ((f"/api/incidents/{iid}/status", {"status": "FALSE_POSITIVE", "note": "not ours"}),
                       (f"/api/incidents/{iid}/comments", {"text": "hi"}), (f"/api/incidents/{iid}/investigate", None),
                       (f"/api/incidents/{iid}/owner", {"email": OUTSIDER})):
        assert outsider.post(path, json=body).status_code == 404, path
    assert iid not in {i["id"] for i in outsider.get("/api/incidents", params={"limit": 1000}).json()}


def test_incident_opened_under_the_wrong_project_is_not_found(eng, setup):
    iid = setup["tt_ids"][0]
    assert eng.get(f"/api/incidents/{iid}", params={"project_id": setup["TT"]}).status_code == 200
    assert eng.get(f"/api/incidents/{iid}", params={"project_id": setup["RE1"]}).status_code == 404
    assert eng.get(f"/api/incidents/{iid}", params={"project_id": "original"}).status_code == 404


def test_project_viewer_reads_but_cannot_change(eng, make_client, setup):
    ensure_user(VIEWER, "viewer")
    eng.post(f"/api/projects/{setup['TT']}/members", json={"email": VIEWER, "role": "viewer"})
    v = make_client("viewer")
    iid = setup["tt_ids"][0]
    assert v.get(f"/api/incidents/{iid}").status_code == 200
    assert v.post(f"/api/incidents/{iid}/comments", json={"text": "x"}).status_code == 403


# ------------------------------------------------------------------ lifecycle, approval, resolution
def test_status_transitions_are_validated(eng, setup):
    i = _investigated(eng, setup["TT"])
    iid = i["id"]
    d = eng.get(f"/api/incidents/{iid}").json()
    allowed = {t["status"] for t in d["allowed_transitions"]}
    assert "REMEDIATING" not in allowed and "AWAITING_APPROVAL" not in allowed      # system-only
    r = eng.post(f"/api/incidents/{iid}/status", json={"status": "REMEDIATING"})
    assert r.status_code == 409
    r = eng.post(f"/api/incidents/{iid}/status", json={"status": "CLOSED", "note": "skip everything"})
    assert r.status_code == 409 and "Cannot change status" in r.json()["detail"]
    assert eng.post(f"/api/incidents/{iid}/status", json={"status": "NOPE"}).status_code == 409


def test_approval_does_not_resolve_and_resolution_needs_a_human(eng, setup):
    iid = _investigated(eng, setup["TT"])["id"]
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["status"] in ("ROOT_CAUSE_IDENTIFIED", "AWAITING_APPROVAL", "INVESTIGATING")
    # approving a read-only diagnostic is recorded but is not remediation (F7)
    diag = d["recommendations"][-1]
    if diag["read_only"] and diag["status"] in ("proposed", "awaiting_approval"):
        before = d["status"]
        assert eng.post(f"/api/recommendations/{diag['id']}/decision", json={"decision": "approve"}).status_code == 200
        assert eng.get(f"/api/incidents/{iid}").json()["status"] == before
    # a disruptive action needs approval first
    r = eng.post(f"/api/incidents/{iid}/recommendations", json={"action_id": "restart_service", "target": "ts-auth-service",
                                                                "rationale": "auth latency"})
    assert r.status_code == 201 and r.json()["approval_required"] and r.json()["status"] == "awaiting_approval"
    rec_id = r.json()["id"]
    d = eng.get(f"/api/incidents/{iid}").json()
    if d["status"] == "INVESTIGATING":                         # inconclusive RCA: confirm a root cause by hand first
        assert eng.post(f"/api/incidents/{iid}/status", json={"status": "ROOT_CAUSE_IDENTIFIED", "note": "checked"}).status_code == 200
    r = eng.post(f"/api/recommendations/{rec_id}/decision", json={"decision": "approve", "comment": "go"})
    assert r.status_code == 200 and r.json()["incident_status"] == "REMEDIATING"
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["status"] == "REMEDIATING" and d["recommendations"][-1]["execution"].startswith("dry run")
    assert eng.post(f"/api/incidents/{iid}/status", json={"status": "RESOLVED"}).status_code == 409        # note required
    r = eng.post(f"/api/incidents/{iid}/status", json={"status": "RESOLVED", "note": "Restarted pods; latency back to baseline."})
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED"
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["resolution_note"].startswith("Restarted") and d["resolved_at"]
    assert not d["can_investigate"] and eng.post(f"/api/incidents/{iid}/investigate").status_code == 409
    assert eng.post(f"/api/incidents/{iid}/status", json={"status": "REOPENED", "note": "latency came back"}).status_code == 200
    lc = eng.get(f"/api/incidents/{iid}/lifecycle").json()
    changes = [p["detail"]["to"] for p in lc["processing"] if p["kind"] == "status_changed"]
    assert changes[-4:] == ["AWAITING_APPROVAL", "REMEDIATING", "RESOLVED", "REOPENED"] or changes[-3:] == ["REMEDIATING", "RESOLVED", "REOPENED"]
    assert lc["telemetry"][0]["kind"] == "baseline" and any(t["kind"] == "first_anomaly" for t in lc["telemetry"])


def test_comments_owner_and_persistence(eng, make_client, setup):
    iid = setup["tt_ids"][-1]
    assert eng.post(f"/api/incidents/{iid}/comments", json={"text": "Checked the auth service logs."}).status_code == 201
    assert eng.post(f"/api/incidents/{iid}/comments", json={"text": ""}).status_code == 422
    assert eng.post(f"/api/incidents/{iid}/owner", json={"email": ENGINEER}).json()["owner"] == ENGINEER
    ensure_user(OUTSIDER, "engineer")
    assert eng.post(f"/api/incidents/{iid}/owner", json={"email": OUTSIDER}).status_code == 422     # not a member
    fresh = make_client("engineer")                                         # new session: data comes from the DB
    d = fresh.get(f"/api/incidents/{iid}").json()
    assert d["owner"] == ENGINEER and any(a["action"] == "comment" and a["detail"]["text"].startswith("Checked") for a in d["audit"])


def test_engineer_proposal_goes_through_the_safety_gate(eng, setup):
    iid = setup["re1_ids"][0]
    assert eng.post(f"/api/incidents/{iid}/recommendations", json={"action_id": "rm_rf", "target": "ts-auth-service"}).status_code == 422
    assert eng.post(f"/api/incidents/{iid}/recommendations", json={"action_id": "restart_service", "target": "not-a-service"}).status_code == 422
    r = eng.post(f"/api/incidents/{iid}/recommendations", json={"action_id": "restart_service", "target": "ts-auth-service",
                                                                "rationale": "CPU stays saturated", "risk_level": "low"})
    assert r.status_code == 201 and r.json()["risk_level"] == "medium" and r.json()["approval_required"]   # risk from allowlist


# ------------------------------------------------------------------ RCA view, missing modalities, inconclusive
def test_rca_view_and_missing_modalities(eng, setup):
    v = eng.get(f"/api/incidents/{setup['re1_ids'][0]}/rca").json()
    assert set(v["missing_modalities"]) == {"logs", "traces"}
    assert any("no logs" in g for g in v.get("evidence_gaps", ["no logs"])) or v["status"] == "not_investigated"
    t = eng.get(f"/api/incidents/{_investigated(eng, setup['TT'])['id']}/rca").json()
    assert t["score_note"].startswith("Scores are softmax") and t["top"] and "upstream" in t["dependencies"]
    an = eng.get(f"/api/incidents/{setup['tt_ids'][0]}/anomalies").json()
    assert an["items"] and "severity_rules" in an["detection"]


def test_inconclusive_rca_keeps_the_incident_investigating(eng, setup, monkeypatch):
    from aiops.contracts import RCAResult
    from aiops.service import pipeline
    real = pipeline.run_rca

    def weak(case, onset, events, incident_id, method="evidence"):
        r = real(case, onset, events, incident_id, method=method)
        return RCAResult(**{**r.model_dump(), "status": "insufficient_evidence"})
    monkeypatch.setattr(pipeline, "run_rca", weak)
    iid = setup["re1_ids"][0]
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["can_investigate"], d["status"]
    r = eng.post(f"/api/incidents/{iid}/investigate")
    assert r.status_code == 200 and r.json()["rca_status"] == "insufficient_evidence"
    v = eng.get(f"/api/incidents/{iid}/rca").json()
    assert v["conclusive"] is False and "inconclusive" in v["message"] and v["probable_root_cause"] is None
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["status"] in ("INVESTIGATING", "AWAITING_APPROVAL") and d["title"].startswith("Inconclusive")


# ------------------------------------------------------------------ AI investigation
def test_investigation_uses_project_scoped_retrieval_and_keeps_history(eng, setup):
    iid = _investigated(eng, setup["TT"])["id"]
    d = eng.get(f"/api/incidents/{iid}").json()
    assert d["can_investigate"], d["status"]                    # REOPENED by the approval test
    r = eng.post(f"/api/incidents/{iid}/investigate")
    assert r.status_code == 200 and r.json()["replaced_previous"] is True
    d = eng.get(f"/api/incidents/{iid}").json()
    past = [x for x in d["investigation"]["retrieved"] if x["kind"] == "incident"]
    assert all(x["metadata"]["source_case"].startswith("RE2-TT__") for x in past)
    h = eng.get(f"/api/incidents/{iid}/investigations").json()
    assert any(x["action"] == "investigation_superseded" and x["detail"]["previous"]["explanation"] for x in h["history"])
    assert h["current"]["steps"]


def test_investigation_failure_keeps_previous_result(eng, setup, monkeypatch):
    from aiops.service import pipeline
    iid = _investigated(eng, setup["TT"])["id"]
    before = eng.get(f"/api/incidents/{iid}").json()
    assert before["can_investigate"], before["status"]

    def boom(*a, **k):
        raise RuntimeError("LLM provider unreachable (simulated)")
    monkeypatch.setattr(pipeline, "investigate_and_persist", boom)
    r = eng.post(f"/api/incidents/{iid}/investigate")
    assert r.status_code == 502 and "previous result was kept" in r.json()["detail"]
    after = eng.get(f"/api/incidents/{iid}").json()
    assert after["investigation"]["explanation"] == before["investigation"]["explanation"]
    assert after["rca"]["candidates"] == before["rca"]["candidates"] and after["status"] == before["status"]
    assert any(a["action"] == "investigation_failed" and "simulated" in a["detail"]["error"] for a in after["audit"])


# ------------------------------------------------------------------ project views, reports, original project
def test_project_views_and_reports_are_scoped(eng, setup):
    for view in ("anomalies", "rca", "investigations"):
        r = eng.get(f"/api/projects/{setup['TT']}/incident-views/{view}")
        assert r.status_code == 200
    an = eng.get(f"/api/projects/{setup['TT']}/incident-views/anomalies").json()
    assert an["total"] > 0 and set(i["incident_id"] for i in an["items"]) <= set(setup["tt_ids"])
    md = eng.get(f"/api/projects/{setup['TT']}/report").text
    assert setup["tt_ids"][0] in md and not any(i in md for i in setup["re1_ids"])
    csv = eng.get(f"/api/projects/{setup['TT']}/report", params={"format": "csv"})
    assert csv.headers["content-type"].startswith("text/csv") and len(csv.text.strip().splitlines()) == 1 + len(set(setup["tt_ids"]))
    g = eng.get(f"/api/projects/{setup['TT']}/topology").json()
    assert g["incidents"] >= 1 and any(n["affected_count"] for n in g["nodes"])


def test_original_project_topology_and_legacy_status(eng):
    from aiops.db.models import IncidentRow, ProjectRow
    from aiops.db.session import session_scope
    from aiops.auth.service import get_user
    from aiops.projects import service as svc
    from aiops.projects.__main__ import ORIGINAL, _as_user
    with session_scope() as s:
        orig = s.query(ProjectRow).filter(ProjectRow.kind == "original").first()
        if orig is None:
            orig = svc.create_original_project(s, _as_user(get_user(s, ENGINEER)), {**ORIGINAL, "name": f"Orig {time.time_ns()}"})
        oid = orig.id
        s.add(IncidentRow(id="INC-legacy0001", case_id="RE1-OB__adservice_cpu__1", source_dataset="RE1-OB",
                          application="online-boutique", start_time=1.0, end_time=2.0, estimated_onset=1.0, severity="warning",
                          status="APPROVED", affected_services=["adservice"], n_raw_alerts=1, n_events=0))
    d = eng.get("/api/incidents/INC-legacy0001").json()
    assert d["status"] == "REMEDIATING" and d["project_kind"] == "original"        # legacy value read, not rewritten
    assert d["project_id"] == oid                    # links to the original project's workspace (row itself stores NULL)
    assert eng.get("/api/incidents/INC-legacy0001", params={"project_id": oid}).status_code == 200
    g = eng.get(f"/api/projects/{oid}/topology", params={"application": "sock-shop"}).json()
    assert g["application"] == "sock-shop" and g["nodes"]
    ob = eng.get(f"/api/projects/{oid}/topology", params={"application": "online-boutique"}).json()
    seen = [e for e in ob["edges"] if "observed" in e["origin"]]
    assert ob["observed_edges"] == len(seen) and ob["has_traces"] == bool(seen)       # F9: "both" edges count
    if (config.PIPELINE_REPORTS / "dependency_graph_online-boutique.json").exists():
        assert seen
    assert eng.get(f"/api/projects/{oid}/topology", params={"application": "nope"}).status_code == 422


def test_purging_a_project_removes_its_incidents(eng):
    pid = _variant("RE3-TT", "train-ticket")
    from aiops.projects import analysis
    case = analysis.variant_case_ids("RE3-TT")[0]
    ids = eng.post(f"/api/projects/{pid}/analysis/cases/{case}/replay").json()["incident_ids"]
    assert ids
    eng.delete(f"/api/projects/{pid}")
    name = [p for p in eng.get("/api/projects?trash=true").json() if p["id"] == pid][0]["name"]
    assert eng.post(f"/api/projects/{pid}/purge", json={"confirm_name": name}).status_code == 200
    from aiops.db.models import IncidentRow
    from aiops.db.session import session_scope
    with session_scope() as s:
        assert s.query(IncidentRow).filter(IncidentRow.id.in_(ids)).count() == 0


def test_closing_an_incident_withdraws_open_recommendations(eng, setup):
    """F8: a resolved incident must not keep an approvable recommendation."""
    d = eng.get(f"/api/incidents/{_investigated(eng, setup['RE1'])['id']}").json()
    iid = d["id"]
    r = eng.post(f"/api/incidents/{iid}/recommendations",
                 json={"action_id": "collect_diagnostics", "target": d["affected_services"][0], "rationale": "need dumps"})
    assert r.status_code == 201 and r.json()["status"] == "proposed"
    rec_id = r.json()["id"]
    status = eng.get(f"/api/incidents/{iid}").json()["status"]
    if status in ("INVESTIGATING", "AWAITING_APPROVAL"):
        assert eng.post(f"/api/incidents/{iid}/status", json={"status": "ROOT_CAUSE_IDENTIFIED", "note": "checked by hand"}).status_code == 200
    r = eng.post(f"/api/incidents/{iid}/status", json={"status": "RESOLVED", "note": "Fault window ended; verified metrics."})
    assert r.status_code == 200, r.text
    d = eng.get(f"/api/incidents/{iid}").json()
    assert all(x["status"] not in ("proposed", "awaiting_approval") for x in d["recommendations"])
    assert any(a["action"] == "recommendation_withdrawn" for a in d["audit"])
    assert eng.post(f"/api/recommendations/{rec_id}/decision", json={"decision": "approve"}).status_code == 409


def test_repair_moves_only_stale_awaiting_approval_rows(eng):
    """Pre-P15 rows set to AWAITING_APPROVAL without a pending approval are corrected, audited; real requests stay."""
    from aiops.db.models import IncidentRow, RecommendationRow
    from aiops.db.session import session_scope
    from aiops.incidents.__main__ import repair_statuses
    base = dict(case_id="RE1-OB__adservice_cpu__1", source_dataset="RE1-OB", application="online-boutique", start_time=1.0,
                end_time=2.0, estimated_onset=1.0, severity="warning", status="AWAITING_APPROVAL", affected_services=["adservice"],
                n_raw_alerts=1, n_events=0)
    stale, real = f"INC-stale{time.time_ns() % 10**5:05d}", f"INC-realw{time.time_ns() % 10**5:05d}"
    with session_scope() as s:
        s.add(IncidentRow(id=stale, **base))
        s.add(IncidentRow(id=real, **base))
        s.flush()
        s.add(RecommendationRow(id=f"REC-{stale}", incident_id=stale, action_id="collect_diagnostics", target="adservice",
                                risk_level="low", approval_required=False, steps=[], rationale="r", status="proposed"))
        s.add(RecommendationRow(id=f"REC-{real}", incident_id=real, action_id="restart_service", target="adservice",
                                risk_level="medium", approval_required=True, steps=[], rationale="r", status="awaiting_approval"))
    dry = {x["incident"] for x in repair_statuses(apply=False)}
    assert stale in dry and real not in dry
    assert eng.get(f"/api/incidents/{stale}").json()["status"] == "AWAITING_APPROVAL"          # dry run changed nothing
    repair_statuses(apply=True)
    d = eng.get(f"/api/incidents/{stale}").json()
    assert d["status"] == "INVESTIGATING"                                                     # no RCA stored -> not "identified"
    assert any(a["action"] == "status_changed" and a["actor"] == "system-repair" for a in d["audit"])
    assert eng.get(f"/api/incidents/{real}").json()["status"] == "AWAITING_APPROVAL"
    assert stale not in {x["incident"] for x in repair_statuses(apply=False)}                 # idempotent
