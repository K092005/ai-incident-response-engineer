"""P4.1 Per-service evidence given an anomaly time T_a.

For every service and canonical metric, compares the window AFTER T_a with
the window BEFORE it (the whole pre-anomaly part of the case):
  shift_<m>   = (median_after - median_before) / robust_scale_before   (BARO-style, signed)
  nsigma_<m>  = (mean_after - mean_before) / std_before                (N-sigma, signed)
Plus, per service:
  onset       = first time after T_a - LOOKBACK where >= 3 of 6 points have
                |z| > ONSET_K (temporal precedence evidence)
  log_events / trace_events = detector events attributed to the service after T_a - LOOKBACK
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from aiops.contracts import AnomalyEvent
from aiops.data.harmonize import CANONICAL_METRICS
from aiops.data.loader import CaseData
from aiops.detection.base import episodes, robust_stats

AFTER_SEC = 300
LOOKBACK = 120
ONSET_K = 5.0
RESOURCE = ["cpu", "mem", "disk_io", "sockets"]
LATENCY = ["latency_p50", "latency_p90"]


def service_shifts(case: CaseData, t_a: float, after_sec: int = AFTER_SEC) -> pd.DataFrame:
    m = case.metrics
    if m.empty:
        return pd.DataFrame()
    m = m[m["timestamp"] < t_a + after_sec].sort_values(["service", "timestamp"]).reset_index(drop=True)
    before = m["timestamp"] < t_a
    med, scale = robust_stats(m, CANONICAL_METRICS, "service", before)
    after = m[~before]
    if after.empty:
        return pd.DataFrame()
    med_after = after.groupby("service")[CANONICAL_METRICS].median()
    shift = (med_after - med.reindex(med_after.index)) / scale.reindex(med_after.index)

    mb = m[before].groupby("service")[CANONICAL_METRICS]
    mean_b, std_b = mb.mean(), mb.std().fillna(0)
    std_b = np.maximum(std_b, np.maximum(0.05 * mean_b.abs(), 1e-3)).reindex(med_after.index)
    nsig = (after.groupby("service")[CANONICAL_METRICS].mean() - mean_b.reindex(med_after.index)) / std_b

    out = pd.DataFrame(index=med_after.index)
    for c in CANONICAL_METRICS:
        out[f"shift_{c}"] = shift[c]
        out[f"nsigma_{c}"] = nsig[c]
    sh = out[[f"shift_{c}" for c in CANONICAL_METRICS]].abs()
    out["max_shift"] = sh.max(axis=1).fillna(0)
    out["top_metric"] = sh.fillna(-1).idxmax(axis=1).str.replace("shift_", "", regex=False)
    out["max_nsigma"] = out[[f"nsigma_{c}" for c in CANONICAL_METRICS]].abs().max(axis=1).fillna(0)
    out["resource_shift"] = out[[f"shift_{c}" for c in RESOURCE]].abs().max(axis=1).fillna(0)
    out["latency_shift"] = out[[f"shift_{c}" for c in LATENCY]].abs().max(axis=1).fillna(0)
    out["error_shift"] = out["shift_error"].fillna(0)

    # onset: z relative to the pre-anomaly window
    z = (m[CANONICAL_METRICS] - m[["service"]].join(med, on="service")[CANONICAL_METRICS]) / \
        m[["service"]].join(scale, on="service")[CANONICAL_METRICS]
    zmax = z.abs().max(axis=1).fillna(0).to_numpy()
    onset = {}
    ts_all = m["timestamp"].to_numpy()
    for svc, idx in m.groupby("service").groups.items():
        idx = np.asarray(idx)
        sel = idx[ts_all[idx] >= t_a - LOOKBACK]
        eps = episodes(zmax[sel] > ONSET_K, m=3, n=6)
        onset[svc] = float(ts_all[sel][eps[0].onset_idx]) if eps else np.inf
    out["onset"] = pd.Series(onset)
    return out


def event_counts(events: list[AnomalyEvent], t_a: float) -> pd.DataFrame:
    rows = [{"service": e.service, "signal": e.signal_type, "score": e.score}
            for e in events if e.timestamp >= t_a - LOOKBACK]
    if not rows:
        return pd.DataFrame(columns=["log_events", "trace_events", "metric_events"])
    df = pd.DataFrame(rows)
    piv = df.pivot_table(index="service", columns="signal", values="score", aggfunc="count", fill_value=0)
    return pd.DataFrame({
        "log_events": piv.get("log", 0), "trace_events": piv.get("trace", 0), "metric_events": piv.get("metric", 0),
    }).fillna(0)
