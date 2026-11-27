"""P2.5 Trace anomaly detector on 1-minute caller->callee edge statistics.

Per edge, against the warm-up minutes:
  * latency  - robust z of mean edge latency (scale floor: 10% of median, 1 ms)
  * errors   - error-rate increase of >= MIN_RATE_INCREASE with >= MIN_ERRORS errors
The event is attributed to the CALLEE (destination) - the edge latency
includes the callee's processing time. Stamped at minute end (t+60).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from aiops import config
from aiops.contracts import AnomalyEvent
from aiops.detection.base import MAD_K, score_from_ratio

LAT_K = 6.0
MIN_REQUESTS = 5
MIN_ERRORS = 5
MIN_RATE_INCREASE = 0.05


def detect(edges: pd.DataFrame, start: float, after: float | None = None, case_id: str | None = None,
           k: float = LAT_K) -> list[AnomalyEvent]:
    if edges.empty:
        return []
    e = edges[edges["timestamp"] >= start // 60 * 60 + 60 * (start % 60 > 0)].copy()
    warm_end = start + config.WARMUP_SEC
    e["err_rate"] = e["error_count"] / e["request_count"].clip(lower=1)
    ref = e[e["timestamp"] + 60 <= warm_end]
    key = ["source_service", "destination_service"]
    stats = ref.groupby(key).agg(lat_med=("mean_latency_ms", "median"), err_ref=("err_rate", "mean"))
    mad = ref.join(stats, on=key).assign(d=lambda d: (d.mean_latency_ms - d.lat_med).abs()).groupby(key)["d"].median()
    stats["lat_scale"] = np.maximum.reduce([MAD_K * mad.reindex(stats.index).fillna(0).to_numpy(),
                                            0.1 * stats["lat_med"].to_numpy(), np.ones(len(stats))])
    live = e[e["timestamp"] + 60 > warm_end].join(stats, on=key, how="inner")
    events: list[AnomalyEvent] = []
    fired: set[tuple] = set()
    for r in live.sort_values("timestamp").itertuples(index=False):
        stamp = float(r.timestamp + 60)
        if after is not None and stamp < after:
            continue
        edge = f"{r.source_service}->{r.destination_service}"
        if r.request_count >= MIN_REQUESTS:
            z = (r.mean_latency_ms - r.lat_med) / r.lat_scale
            if z > k and (edge, "lat") not in fired:
                fired.add((edge, "lat"))
                events.append(AnomalyEvent(
                    case_id=case_id, timestamp=stamp, service=r.destination_service, signal_type="trace",
                    detector="traces", metric_name=f"latency:{edge}", observed_value=float(r.mean_latency_ms),
                    baseline_value=float(r.lat_med), deviation=float(z), score=float(score_from_ratio(z / k)),
                    trace_refs=[edge]))
        inc = r.err_rate - r.err_ref
        if r.error_count >= MIN_ERRORS and inc >= MIN_RATE_INCREASE and (edge, "err") not in fired:
            fired.add((edge, "err"))
            events.append(AnomalyEvent(
                case_id=case_id, timestamp=stamp, service=r.destination_service, signal_type="trace",
                detector="traces", metric_name=f"errors:{edge}", observed_value=float(r.err_rate),
                baseline_value=float(r.err_ref), deviation=float(inc / MIN_RATE_INCREASE),
                score=float(score_from_ratio(inc / MIN_RATE_INCREASE)), trace_refs=[edge]))
    return events
