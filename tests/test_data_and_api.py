"""Integration tests against the real case store (skipped if it is not built)."""
import json

import pytest

from aiops import config
from auth_helpers import ENGINEER

pytestmark = pytest.mark.skipif(not any(config.CASE_STORE.glob("*/meta.json")), reason="case store not built")

LABEL_KEYS = {"root_cause_service", "fault_type", "fault_code_raw", "fault_start_time", "root_cause_text"}


def test_case_store_has_no_ground_truth():
    from aiops.data.loader import list_cases, load_case
    metas = list_cases()
    assert len(metas) == 736
    assert not any(LABEL_KEYS & set(m) for m in metas)
    c = load_case(metas[0]["combined_case_id"])
    for df in (c.metrics, c.features, c.logs, c.edges, c.spans, c.log_templates):
        assert not (LABEL_KEYS & set(df.columns))


def test_history_uses_train_cases_only():
    from aiops.data import labels as L
    p = config.KB_INDEX_DIR / "history_docs.json"
    if not p.exists():
        pytest.skip("history not built")
    docs = json.loads(p.read_text())
    split = L.split_of()
    assert docs and all(split[d["metadata"]["source_case"]] == "train" for d in docs)


def test_no_pseudo_nodes_in_store():
    from aiops.data.loader import load_case
    c = load_case("RE1-OB__adservice_cpu__1")
    assert not set(c.metrics["service"]) & {"PassthroughCluster", "main", "loadgenerator", "frontend-external"}


@pytest.fixture
def client(make_client):
    return make_client("engineer")


def test_api_end_to_end(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["cases_in_store"] == 736
    val = client.get("/api/cases", params={"split": "val"}).json()
    assert len(val) == 146 and all(c["split"] == "val" for c in val)

    cid = "RE2-OB__checkoutservice_cpu__1"
    r = client.post(f"/api/cases/{cid}/replay")
    assert r.status_code == 200
    ids = r.json()["incident_ids"]
    assert ids
    lst = client.get("/api/incidents", params={"case_id": cid}).json()
    inv = [i for i in lst if i["recommendation"]]
    assert inv, "at least one incident should be investigated"
    inc = client.get(f"/api/incidents/{inv[0]['id']}").json()
    assert inc["rca"]["candidates"] and inc["investigation"]["explanation"]
    assert inc["investigation"]["grounding"]["grounded"]
    assert any(a["action"] == "recommendation_proposed" for a in inc["audit"])

    tl = client.get(f"/api/incidents/{inc['id']}/timeline").json()
    assert tl["series"] and tl["events"]
    g = client.get(f"/api/incidents/{inc['id']}/graph").json()
    assert any(n["rank"] == 1 for n in g["nodes"])

    rec_id = inc["recommendations"][0]["id"]
    xss = '<img src=x onerror="alert(1)">'
    d = client.post(f"/api/recommendations/{rec_id}/decision",
                    json={"decision": "approve", "reviewer": "someone-else", "comment": xss})
    assert d.status_code == 200 and d.json()["status"] == "dry_run_executed"
    after = client.get(f"/api/incidents/{inc['id']}")
    appr = after.json()["recommendations"][0]["approvals"][0]
    assert appr["reviewer"] == ENGINEER                     # from the session, not the body
    assert appr["comment"] == xss and after.headers["content-type"].startswith("application/json")
    assert any(a["actor"] == ENGINEER for a in after.json()["audit"])
    again = client.post(f"/api/recommendations/{rec_id}/decision", json={"decision": "reject"})
    assert again.status_code == 409
    bad = client.post(f"/api/recommendations/{rec_id}/decision", json={"decision": "maybe"})
    assert bad.status_code == 422
