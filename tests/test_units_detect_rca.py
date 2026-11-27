"""Synthetic tests for the log detector and the RCA rankers."""
import networkx as nx
import numpy as np
import pandas as pd

from aiops.detection import logs as log_det
from aiops.rca.methods import baro, evidence_features, pagerank


def _templates(new_after: float | None, spike_after: float | None, noise: bool = True):
    rows = []
    for t in range(0, 900, 60):
        rows.append({"timestamp": t, "service": "svc", "event_id": "E-normal", "count": 100})
        if noise:
            rows.append({"timestamp": t, "service": "svc", "event_id": "E-zipkin", "count": 40})  # constant noise
        if new_after is not None and t >= new_after:
            rows.append({"timestamp": t, "service": "svc", "event_id": "E-oom", "count": 12})
        if spike_after is not None and t >= spike_after:
            rows[-1 if new_after is None else -2]["count"] = 400
    return pd.DataFrame(rows)


def test_log_detector_ignores_constant_noise():
    ev = log_det.detect(_templates(None, None), pd.DataFrame(), "online-boutique", start=0, after=240)
    assert ev == []


def test_log_detector_finds_new_template_and_spike():
    ev = log_det.detect(_templates(new_after=480, spike_after=None), pd.DataFrame(), "online-boutique", start=0, after=240)
    kinds = {e.metric_name.split(":")[0] for e in ev}
    assert "new_template" in kinds and min(e.timestamp for e in ev) == 540   # stamped at minute end
    ev2 = log_det.detect(_templates(new_after=None, spike_after=480), pd.DataFrame(), "online-boutique", start=0, after=240)
    assert any(e.metric_name.startswith("template_spike") for e in ev2)


def _evidence_frame():
    # frontend -> checkout -> payment ; payment is the root cause (own CPU shift, earliest onset)
    ev = pd.DataFrame({
        "max_shift": [8.0, 12.0, 40.0, 0.5],
        "max_nsigma": [8.0, 12.0, 40.0, 0.5],
        "onset": [180.0, 120.0, 60.0, np.inf],
        "latency_shift": [8.0, 12.0, 10.0, 0.2],
        "resource_shift": [0.5, 0.8, 40.0, 0.1],
        "error_shift": [0.0, 0.0, 0.0, 0.0],
        "log_events": [0, 0, 2, 0], "trace_events": [1, 1, 1, 0],
    }, index=["frontend", "checkout", "payment", "email"])
    g = nx.DiGraph([("frontend", "checkout"), ("checkout", "payment"), ("checkout", "email")])
    return ev, g


def test_rankers_put_root_cause_first():
    ev, g = _evidence_frame()
    for scores in (baro(ev), pagerank(ev, g)):
        assert max(scores, key=scores.get) == "payment"


def test_evidence_features_capture_victims_and_coverage():
    ev, g = _evidence_frame()
    f = evidence_features(ev, g, {"logs": True, "traces": True})
    assert f.loc["frontend", "victim_penalty"] == 1.0 and f.loc["payment", "victim_penalty"] == 0.0
    assert f.loc["payment", "coverage"] == 1.0          # both anomalous services call payment (transitively)
    assert f.loc["payment", "temporal"] == 1.0          # earliest onset
