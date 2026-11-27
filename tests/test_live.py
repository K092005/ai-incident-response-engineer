"""P10.7 Live-mode tests (need the case store)."""
import time

import pytest

from aiops import config
from auth_helpers import ENGINEER

pytestmark = pytest.mark.skipif(not any(config.CASE_STORE.glob("*/meta.json")), reason="case store not built")

CASE = "RE2-OB__checkoutservice_cpu__2"


def test_window_exposes_only_complete_buckets():
    from aiops.data.loader import load_case
    c = load_case(CASE)
    for offset in (65, 245, 601, 777):
        now = c.start + offset
        w = c.window(c.start, now)
        assert (w.metrics["timestamp"] + config.DETECT_STEP_SEC <= now).all()
        for df in (w.log_templates, w.edges, w.features):
            if not df.empty:
                assert (df["timestamp"] + 60 <= now).all()
        if not w.logs.empty:
            assert (w.logs["timestamp"] < now).all()


def test_replay_feed_clock_and_snapshot():
    from aiops.live.feed import ReplayFeed
    f = ReplayFeed(CASE, speed=0)
    assert f.now() == f.info.start and not f.finished()
    f.advance_to(f.info.start + 300)
    assert f.snapshot().metrics["timestamp"].max() + config.DETECT_STEP_SEC <= f.now()
    f.advance_to(f.info.end + 999)
    assert f.finished()


def test_live_matches_batch_detection():
    """Trigger alerts raised tick-by-tick must equal the offline run: the live
    engine never sees the future, and offline results transfer to live mode."""
    from aiops.data.loader import load_case
    from aiops.detection.runner import run_detection, trigger_detectors
    from aiops.live.session import replay_session
    trig = trigger_detectors()
    batch = {(e.fingerprint, e.timestamp) for e in run_detection(load_case(CASE)) if e.detector in trig}
    s = replay_session(CASE, speed=0, persist=False).run_blocking()
    assert s.status == "finished", s.error
    live = {(e.fingerprint, e.timestamp) for e in s.events if e.detector in trig}
    assert batch and live == batch
    assert s.incidents and s.incidents[0].investigated


def test_live_api_session_streams_to_completion(make_client):
    with make_client("engineer") as client:
        r = client.post("/api/live/sessions", json={"case_id": CASE, "speed": 120, "rca_delay_sec": 120})
        assert r.status_code == 200
        sid = r.json()["session_id"]
        assert client.post("/api/live/sessions", json={"case_id": CASE, "speed": 500}).status_code == 422
        deadline = time.time() + 240
        state = None
        while time.time() < deadline:
            state = client.get(f"/api/live/sessions/{sid}").json()
            if state["status"] in ("finished", "failed", "stopped"):
                break
            time.sleep(2)
        assert state and state["status"] == "finished", state
        types = {e["type"] for e in client.get(f"/api/live/sessions/{sid}/events").json()}
        assert {"started", "tick", "incident_opened", "rca_ready", "finished"} <= types
        inc = state["incidents"][0]
        assert inc["investigated"] and inc["recommendation"]
        detail = client.get(f"/api/incidents/{inc['incident_id']}").json()
        assert detail["rca"]["candidates"] and any(a["detail"].get("mode") == "live" for a in detail["audit"])
        tl = client.get(f"/api/live/sessions/{sid}/timeline").json()
        assert tl["series"]
        assert state["started_by"] == ENGINEER
        # a malformed Last-Event-ID must not break the (already finished) stream
        with client.stream("GET", f"/api/live/sessions/{sid}/stream", headers={"Last-Event-ID": "abc"}) as r:
            assert r.status_code == 200 and "event: end" in "".join(r.iter_text())
