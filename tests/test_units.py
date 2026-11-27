"""Unit tests on synthetic inputs (no dataset needed)."""
import networkx as nx
import numpy as np
import pandas as pd
import pytest

from aiops.agent import actions, grounding
from aiops.contracts import AnomalyEvent, Evidence, RCACandidate, RCAResult, Recommendation
from aiops.correlation.grouping import correlate, dedup
from aiops.data.harmonize import harmonize_wide
from aiops.detection import zscore
from aiops.detection.base import episodes, score_from_ratio, zframe


def test_contract_roundtrip_and_fingerprint():
    e = AnomalyEvent(timestamp=1.0, service="cart", signal_type="metric", detector="zscore", metric_name="cpu", score=0.7)
    assert e.fingerprint == "cart:metric:cpu:zscore"
    assert AnomalyEvent.model_validate_json(e.model_dump_json()) == e


def test_harmonize_maps_generation_specific_names():
    df = pd.DataFrame({"latency": [1.0], "load": [5.0], "latency-90": [np.nan], "diskio": [3.0]})
    out = harmonize_wide(df)
    assert out.loc[0, "latency_p50"] == 1.0 and out.loc[0, "latency_p90"] == 1.0
    assert out.loc[0, "throughput"] == 5.0 and out.loc[0, "disk_io"] == 3.0
    assert "latency" not in out.columns and "load" not in out.columns


def test_episodes_persistence_and_rearm():
    flags = np.array([0, 1, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1], bool)
    eps = episodes(flags, m=3, n=4, cooldown=3)
    assert [e.onset_idx for e in eps] == [4, 16]      # isolated blip at 1 ignored, re-armed later


def test_score_calibration():
    assert score_from_ratio(1.0) == pytest.approx(0.5)
    assert score_from_ratio(0.0) == 0.0


def _metrics(spike: bool):
    rng = np.random.default_rng(0)
    t = np.arange(0, 900, 10)
    cpu = 1.0 + rng.normal(0, 0.05, len(t))
    if spike:
        cpu[t >= 500] += 10.0
    return pd.DataFrame({"timestamp": t, "service": "svc", "cpu": cpu, "mem": 100.0, "latency_p50": np.nan,
                         "latency_p90": np.nan, "throughput": np.nan, "error": np.nan, "disk_io": np.nan,
                         "sockets": np.nan})


def test_zscore_fires_on_spike_and_not_on_noise():
    for spike in (True, False):
        m = _metrics(spike)
        ev = zscore.detect(zframe(m, 0), m, k=10, m=6, n=9, after=240)
        if spike:
            assert ev and ev[0].metric_name == "cpu" and 500 <= ev[0].timestamp <= 600
        else:
            assert not ev


def _ev(t, svc, metric="cpu"):
    return AnomalyEvent(timestamp=t, service=svc, signal_type="metric", detector="zscore", metric_name=metric, score=0.8)


def test_dedup_and_grouping():
    g = nx.DiGraph([("a", "b"), ("b", "c"), ("x", "y")])
    evs = [_ev(0, "c"), _ev(10, "c"), _ev(20, "b"), _ev(30, "a"), _ev(40, "y"), _ev(5000, "c")]
    assert len(dedup(evs)) == 5
    incs = correlate(evs, "app", g)
    groups = sorted(sorted(i.affected_services) for i in incs)
    assert groups == [["a", "b", "c"], ["c"], ["y"]]
    assert sum(i.n_raw_alerts for i in incs) == len(evs)


def test_trigger_detectors_gate_incidents():
    from aiops.correlation.grouping import primary_incident
    g = nx.DiGraph([("a", "b")])
    weak = AnomalyEvent(timestamp=0, service="a", signal_type="log", detector="logs", metric_name="x", score=0.95)
    weak.severity = "critical"
    strong = _ev(5000, "b")
    strong.severity = "warning"
    incs = correlate([weak, strong], "app", g, trigger={"zscore"})
    sev = {tuple(i.affected_services): i.max_severity for i in incs}
    assert sev[("a",)] == "info" and sev[("b",)] == "warning"
    assert primary_incident(incs).affected_services == ["b"]


def _rec(action, target="cart"):
    return Recommendation(incident_id="I", action_id=action, target=target, risk_level="low")


def test_safety_gate():
    known, ds = {"cart", "redis"}, {"redis"}
    with pytest.raises(actions.SafetyViolation):
        actions.check(_rec("rm_rf_everything"), known, ds, None)
    with pytest.raises(actions.SafetyViolation):
        actions.check(_rec("restart_service", "redis"), known, ds, None)
    with pytest.raises(actions.SafetyViolation):
        actions.check(_rec("scale_out", "unknown-svc"), known, ds, None)
    with pytest.raises(actions.SafetyViolation):
        actions.check(_rec("rollback_deployment"), known, ds, ["scale_out"])
    r = actions.check(_rec("rollback_deployment"), known, ds, None)
    assert r.risk_level == "high" and r.approval_required and r.status == "awaiting_approval"
    r = actions.check(_rec("collect_diagnostics"), known, ds, ["scale_out"])   # read-only always allowed
    assert r.risk_level == "low"


def test_grounding_flags_invented_services_and_ids():
    rca = RCAResult(incident_id="I", method="evidence", status="completed", anomaly_time=0, confidence=0.9,
                    candidates=[RCACandidate(rank=1, service="cartservice", score=1, confidence=0.9)],
                    affected_services=["frontend"], causal_path=["frontend", "cartservice"],
                    evidence=[Evidence(evidence_id="E1", type="metric", service="cartservice", summary="cartservice cpu rose")])
    services = ["frontend", "cartservice", "paymentservice", "redis"]
    ok = grounding.check("cartservice cpu rose [E1]; frontend waits on it.", rca, services)
    assert ok["grounded"]
    bad = grounding.check("paymentservice is down [E9], its mem is high.", rca, services)
    assert not bad["grounded"]
    assert bad["ungrounded_services"] == ["paymentservice"] and bad["unknown_evidence_ids"] == ["E9"]
    assert bad["ungrounded_metrics"] == ["mem"]
