"""P14 dataset-variant projects: isolation, duplicate-variant and failure tests.

Needs the case store (replays real RCAEval cases); skipped without it.
"""
import threading
import time

import pytest
from sqlalchemy import create_engine, inspect, text

from aiops import config
from auth_helpers import ENGINEER, VIEWER, ensure_user, sign_in

pytestmark = pytest.mark.skipif(not any(config.CASE_STORE.glob("*/meta.json")), reason="case store not built")

OTHER = "variant.outsider@test.local"
CASE_A = "RE1-OB__checkoutservice_cpu__1"        # metrics only, fast
CASE_B = "RE2-OB__checkoutservice_cpu__1"        # metrics + logs + traces


def _variant_project(variant, app, name=None):
    from aiops.auth.service import get_user
    from aiops.db.session import session_scope
    from aiops.projects import service as svc
    from aiops.projects.__main__ import _as_user
    ensure_user(ENGINEER, "engineer")
    with session_scope() as s:
        existing = svc.find_variant_project(s, variant)
        if existing is not None:
            return existing.id
        user = _as_user(get_user(s, ENGINEER))
        p = svc.create_variant_project(s, user, variant, app, {
            "name": name or f"{variant} test", "description": "d", "category": "Dataset variant", "start_date": "2026-01-01"})
        p.modalities = ["metrics"]
        return p.id


@pytest.fixture(scope="module")
def projects():
    return {"A": _variant_project("RE1-OB", "online-boutique"), "B": _variant_project("RE2-OB", "online-boutique")}


@pytest.fixture
def eng(make_client):
    return make_client("engineer")


@pytest.fixture
def outsider(make_client):
    ensure_user(OTHER, "engineer")
    return sign_in(make_client(), OTHER)


def _replay(c, pid, case):
    return c.post(f"/api/projects/{pid}/analysis/cases/{case}/replay")


# ------------------------------------------------------------------ duplicates and invalid variants
def test_one_project_per_variant(projects):
    from aiops.auth.service import get_user
    from aiops.db.session import session_scope
    from aiops.projects import service as svc
    from aiops.projects.__main__ import _as_user
    with session_scope() as s:
        user = _as_user(get_user(s, ENGINEER))
        for variant, status in (("RE1-OB", 409), ("RE1OB", 422), ("../RE1-OB", 422), ("", 422)):
            with pytest.raises(svc.ProjectError) as e:
                svc.create_variant_project(s, user, variant, "online-boutique",
                                           {"name": f"dup {time.time_ns()}", "description": "d", "category": "c", "start_date": "2026-01-01"})
            assert e.value.status == status, variant


def test_api_cannot_set_variant_fields(eng):
    r = eng.post("/api/projects", json={"name": f"P {time.time_ns()}", "description": "d", "category": "c",
                                        "start_date": "2026-01-01", "dataset_variant": "RE1-SS", "kind": "original"})
    assert r.status_code == 201 and r.json()["kind"] == "general" and r.json()["dataset_variant"] is None


# ------------------------------------------------------------------ cases are scoped to the variant
def test_project_lists_only_its_own_cases(eng, projects):
    a = eng.get(f"/api/projects/{projects['A']}/analysis").json()
    assert a["variant"] == "RE1-OB" and a["summary"]["cases"] == 125
    assert all(c["case_id"].startswith("RE1-OB__") for c in a["cases"])
    assert {c["split"] for c in a["cases"]} <= {"train", "val", "test"}


@pytest.mark.parametrize("case", [CASE_B, "RE1-SS__carts_cpu__2", "NOPE__x__1", "RE1-OB__adservice_cpu__999"])
def test_cannot_replay_a_case_of_another_variant(eng, projects, case):
    r = _replay(eng, projects["A"], case)
    assert r.status_code == 404 and "not part of dataset variant RE1-OB" in r.json()["detail"]


@pytest.mark.parametrize("case", ["..%5c..%5cx", "a b", "RE1-OB__x%2F..%2F..%2Fy"])
def test_replay_rejects_malformed_case_ids(eng, projects, case):
    assert _replay(eng, projects["A"], case).status_code in (404, 422)


def test_general_project_has_no_cases(eng):
    pid = eng.post("/api/projects", json={"name": f"G {time.time_ns()}", "description": "d", "category": "c",
                                          "start_date": "2026-01-01"}).json()["id"]
    assert eng.get(f"/api/projects/{pid}/analysis").status_code == 409
    assert _replay(eng, pid, CASE_A).status_code == 409


# ------------------------------------------------------------------ incidents belong to one project only
@pytest.fixture(scope="module")
def replayed(projects):
    """One real replay per project (module scope: runs once)."""
    from fastapi.testclient import TestClient
    from aiops.api.main import app
    ensure_user(ENGINEER, "engineer")
    c = sign_in(TestClient(app), ENGINEER)
    ra, rb = _replay(c, projects["A"], CASE_A), _replay(c, projects["B"], CASE_B)
    assert ra.status_code == 200 and rb.status_code == 200, (ra.text, rb.text)
    return {"A": ra.json()["incident_ids"], "B": rb.json()["incident_ids"]}


def test_incidents_are_scoped_to_their_project(eng, projects, replayed):
    assert replayed["A"] and replayed["B"]
    original = {i["id"] for i in eng.get("/api/incidents", params={"limit": 1000, "project_id": "original"}).json()}
    everything = {i["id"] for i in eng.get("/api/incidents", params={"limit": 1000}).json()}   # global list (P15)
    a = {i["id"] for i in eng.get("/api/incidents", params={"project_id": projects["A"]}).json()}
    b = {i["id"] for i in eng.get("/api/incidents", params={"project_id": projects["B"]}).json()}
    assert set(replayed["A"]) <= a and set(replayed["B"]) <= b
    assert not (a & b) and not (a & original) and not (b & original)       # no leakage in any direction
    assert a | b | original <= everything
    detail = eng.get(f"/api/incidents/{replayed['A'][0]}").json()
    assert detail["project_id"] == projects["A"] and detail["source_dataset"] == "RE1-OB"
    summary = eng.get(f"/api/projects/{projects['A']}/analysis").json()["summary"]
    assert summary["incidents"] >= len(replayed["A"]) and summary["analysed_cases"] >= 1
    assert eng.get(f"/api/projects/{projects['A']}").json()["processing_status"] in ("partially_analysed", "analysed")


def test_outsider_cannot_read_or_change_project_incidents(outsider, projects, replayed):
    inc = replayed["B"][0]
    for path in (f"/api/incidents/{inc}", f"/api/incidents/{inc}/timeline", f"/api/incidents/{inc}/graph",
                 f"/api/projects/{projects['B']}/analysis", f"/api/projects/{projects['B']}/topology",
                 f"/api/projects/{projects['B']}/history", f"/api/projects/{projects['B']}/knowledge?q=cpu"):
        assert outsider.get(path).status_code == 404, path
    assert outsider.get("/api/incidents", params={"project_id": projects["B"]}).status_code == 404
    assert all(i["id"] != inc for i in outsider.get("/api/incidents", params={"limit": 1000}).json())
    assert _replay(outsider, projects["B"], CASE_B).status_code == 404


def test_project_viewer_reads_but_cannot_act(eng, make_client, projects, replayed):
    ensure_user(VIEWER, "viewer")
    eng.post(f"/api/projects/{projects['B']}/members", json={"email": VIEWER, "role": "viewer"})
    v = make_client("viewer")
    inc = eng.get(f"/api/incidents/{replayed['B'][0]}").json()
    assert v.get(f"/api/incidents/{inc['id']}").status_code == 200
    assert _replay(v, projects["B"], CASE_B).status_code == 403
    if inc["recommendations"]:
        r = v.post(f"/api/recommendations/{inc['recommendations'][0]['id']}/decision", json={"decision": "approve"})
        assert r.status_code == 403


def test_decision_on_another_projects_incident_is_refused(outsider, eng, replayed):
    inc = eng.get(f"/api/incidents/{replayed['A'][0]}").json()
    if not inc["recommendations"]:
        pytest.skip("incident was not investigated")
    r = outsider.post(f"/api/recommendations/{inc['recommendations'][0]['id']}/decision", json={"decision": "approve"})
    assert r.status_code == 404


# ------------------------------------------------------------------ knowledge, topology, history
def test_knowledge_retrieval_stays_in_the_variant(eng, projects):
    docs = eng.get(f"/api/projects/{projects['B']}/knowledge", params={"q": "checkoutservice cpu saturation latency", "k": 10}).json()
    incidents = [d for d in docs if d["kind"] == "incident"]
    assert incidents, docs
    assert all(d["source_case"].startswith("RE2-OB__") for d in incidents)


def test_kb_source_filter_unit():
    from aiops.knowledge.index import kb
    k = kb()
    for v in ("RE1-OB", "RE3-TT"):
        got = k.search("memory leak in a service", k=8, kinds=["incident"], sources=[v])
        assert got and all(d.metadata["source_case"].startswith(v + "__") for d in got)
    assert k.search("memory leak", k=5, kinds=["incident"], sources=["NOPE"]) == []


def test_topology_uses_only_the_variants_observed_edges(eng, projects):
    a = eng.get(f"/api/projects/{projects['A']}/topology").json()     # RE1: metrics only
    b = eng.get(f"/api/projects/{projects['B']}/topology").json()     # RE2-OB: traces
    assert a["observed_edges"] == 0 and all(e["origin"] == "configured" for e in a["edges"])
    assert b["observed_edges"] > 0 and any("observed" in e["origin"] for e in b["edges"])
    assert {n["id"] for n in a["nodes"]} == {n["id"] for n in b["nodes"]}   # same application


def test_history_is_per_project(eng, projects, replayed):
    ha = eng.get(f"/api/projects/{projects['A']}/history").json()
    hb = eng.get(f"/api/projects/{projects['B']}/history").json()
    assert any(h["action"] == "project_case_analysed" and h["detail"]["case_id"] == CASE_A for h in ha)
    assert all(h["detail"].get("project_id") == projects["A"] for h in ha)
    assert all(h["detail"].get("case_id") != CASE_A for h in hb)


# ------------------------------------------------------------------ concurrency and deletion
def test_same_case_cannot_run_twice_at_once(projects, monkeypatch):
    from aiops.auth.service import get_user
    from aiops.db.session import session_scope
    from aiops.projects import analysis
    from aiops.projects.__main__ import _as_user
    from aiops.service import pipeline
    gate = threading.Event()
    monkeypatch.setattr(pipeline, "process_case", lambda *a, **k: (gate.wait(10), [])[1])
    with session_scope() as s:
        user = _as_user(get_user(s, ENGINEER))
    results = []
    t = threading.Thread(target=lambda: results.append(analysis.replay_case(user, projects["A"], CASE_A)))
    t.start()
    time.sleep(0.3)
    with pytest.raises(analysis.ProjectError) as e:
        analysis.replay_case(user, projects["A"], CASE_A)
    assert e.value.status == 409
    gate.set()
    t.join()
    assert results and results[0]["incident_ids"] == []


def test_simultaneous_processing_in_two_projects(eng, projects):
    out = {}

    def run(key, case):
        out[key] = _replay(eng, projects[key], case)
    ts = [threading.Thread(target=run, args=("A", "RE1-OB__cartservice_cpu__2")),
          threading.Thread(target=run, args=("B", "RE2-OB__checkoutservice_delay__1"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out["A"].status_code == 200 and out["B"].status_code == 200, (out["A"].text, out["B"].text)
    for key, other in (("A", "B"), ("B", "A")):
        ids = set(out[key].json()["incident_ids"])
        mine = {i["id"] for i in eng.get("/api/incidents", params={"project_id": projects[key], "limit": 1000}).json()}
        theirs = {i["id"] for i in eng.get("/api/incidents", params={"project_id": projects[other], "limit": 1000}).json()}
        assert ids <= mine and not ids & theirs


def test_project_deleted_during_processing_discards_its_results(eng, projects, monkeypatch):
    from aiops.auth.service import get_user
    from aiops.db.models import IncidentRow, ProjectRow
    from aiops.db.session import session_scope
    from aiops.projects import analysis
    from aiops.projects.__main__ import _as_user
    from aiops.service import pipeline
    pid = _variant_project("RE3-SS", "sock-shop")
    real = pipeline.process_case

    def run_then_delete(*a, **k):
        ids = real(*a, **k)
        with session_scope() as s:
            s.get(ProjectRow, pid).deleted_at = time.time()      # someone moves it to the trash meanwhile
        return ids
    monkeypatch.setattr(pipeline, "process_case", run_then_delete)
    with session_scope() as s:
        user = _as_user(get_user(s, ENGINEER))
    case = analysis.variant_case_ids("RE3-SS")[0]
    with pytest.raises(analysis.ProjectError) as e:
        analysis.replay_case(user, pid, case)
    assert e.value.status == 409
    with session_scope() as s:
        assert s.query(IncidentRow).filter(IncidentRow.project_id == pid).count() == 0
        s.get(ProjectRow, pid).deleted_at = None


def test_deleting_one_project_keeps_the_others(eng, projects, replayed):
    pid = _variant_project("RE2-SS", "sock-shop")
    up = eng.post(f"/api/projects/{pid}/files", params={"kind": "dataset"}, content=b"a,b\n1,2\n", headers={"X-File-Name": "x.csv"})
    assert up.status_code == 201
    assert eng.delete(f"/api/projects/{pid}").status_code == 200
    name = eng.get("/api/projects?trash=true").json()
    assert eng.post(f"/api/projects/{pid}/purge", json={"confirm_name": [p for p in name if p["id"] == pid][0]["name"]}).status_code == 200
    b = {i["id"] for i in eng.get("/api/incidents", params={"project_id": projects["B"]}).json()}
    assert set(replayed["B"]) <= b
    assert eng.get(f"/api/projects/{projects['A']}").status_code == 200


def test_original_project_is_protected(eng):
    from aiops.auth.service import get_user
    from aiops.db.models import ProjectRow
    from aiops.db.session import session_scope
    from aiops.projects import service as svc
    from aiops.projects.__main__ import ORIGINAL, _as_user
    with session_scope() as s:
        orig = s.query(ProjectRow).filter(ProjectRow.kind == "original").first()
        if orig is None:
            orig = svc.create_original_project(s, _as_user(get_user(s, ENGINEER)), {**ORIGINAL, "name": f"Original {time.time_ns()}"})
        pid = orig.id
    r = eng.delete(f"/api/projects/{pid}")
    assert r.status_code == 403 and "original" in r.json()["detail"]
    with session_scope() as s:
        with pytest.raises(svc.ProjectError):
            svc.create_original_project(s, _as_user(get_user(s, ENGINEER)), {**ORIGINAL, "name": "second original"})


def test_additive_migration_keeps_existing_rows(tmp_path):
    from aiops.db.session import _add_missing_columns
    eng = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with eng.begin() as c:   # an incidents table as it was before P14 (no project_id)
        c.execute(text("CREATE TABLE incidents (id VARCHAR(32) PRIMARY KEY, case_id VARCHAR(128))"))
        c.execute(text("INSERT INTO incidents VALUES ('INC-1', 'RE1-OB__x__1')"))
    _add_missing_columns(eng)
    _add_missing_columns(eng)                                   # idempotent
    cols = {c["name"] for c in inspect(eng).get_columns("incidents")}
    assert "project_id" in cols
    with eng.begin() as c:
        assert c.execute(text("SELECT id, project_id FROM incidents")).fetchall() == [("INC-1", None)]
