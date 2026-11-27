"""P2.1 Robust z-score detector (statistical baseline).

For every service and canonical metric: z = (x - median_ref) / scale_ref,
where the reference is the service's own warm-up window. A point is flagged
when |z| > k; an alert fires on m-of-n persistence (default 3 of 6 points =
30 s of 60 s at 10 s resolution). Fully causal: the reference window is in
the past and persistence only looks backwards.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from aiops.contracts import AnomalyEvent
from aiops.data.harmonize import CANONICAL_METRICS
from aiops.detection.base import episodes, score_from_ratio

DEFAULT_K = 6.0


def detect(zf: pd.DataFrame, metrics: pd.DataFrame, k: float = DEFAULT_K, m: int = 3, n: int = 6,
           after: float | None = None, case_id: str | None = None) -> list[AnomalyEvent]:
    """zf: output of base.zframe (same row order as metrics sorted by service, timestamp)."""
    if zf.empty:
        return []
    med = zf.attrs.get("median")
    ms = metrics.sort_values(["service", "timestamp"]).reset_index(drop=True)
    events: list[AnomalyEvent] = []
    for service, idx in zf.groupby("service").groups.items():
        sub = zf.loc[idx]
        ts = sub["timestamp"].to_numpy()
        for metric in CANONICAL_METRICS:
            z = sub[f"z_{metric}"].to_numpy(dtype=float)
            if np.all(np.isnan(z)):
                continue
            flags = np.abs(np.nan_to_num(z)) > k
            for ep in episodes(flags, m=m, n=n):
                t = float(ts[ep.onset_idx])
                if after is not None and t < after:
                    continue
                zval = float(z[ep.onset_idx])
                obs = ms.loc[idx[ep.onset_idx], metric] if metric in ms.columns else None
                base = float(med.loc[service, metric]) if med is not None and service in med.index else None
                events.append(AnomalyEvent(
                    case_id=case_id, timestamp=t, service=service, signal_type="metric",
                    detector="zscore", metric_name=metric,
                    observed_value=None if obs is None or pd.isna(obs) else float(obs),
                    baseline_value=None if base is None or pd.isna(base) else base,
                    deviation=zval, score=float(score_from_ratio(abs(zval) / k)),
                ))
    return events
