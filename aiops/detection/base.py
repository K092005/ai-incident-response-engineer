"""Shared detection primitives.

* reference statistics from the warm-up window (first WARMUP_SEC of a case)
* robust z-scores  z = (x - median_ref) / max(1.4826*MAD_ref, floors)
* causal alert episodes with m-of-n persistence and cool-down re-arming
* score calibration: every detector expresses its raw output as an
  exceedance ratio r (r = 1 exactly at its threshold) and
  score = 1 - 2^(-r)  ->  0.5 at threshold, 0.75 at 2x, 0.875 at 3x.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from aiops import config
from aiops.data.harmonize import CANONICAL_METRICS

MAD_K = 1.4826
REL_FLOOR = 0.05      # scale >= 5% of |median|  (keeps flat-but-nonzero series sane)
ABS_FLOOR = 1e-3
Z_CLIP = 1e4


def score_from_ratio(r: float | np.ndarray) -> float | np.ndarray:
    return 1.0 - np.power(2.0, -np.maximum(r, 0.0))


def reference_mask(df: pd.DataFrame, start: float, warmup: int = config.WARMUP_SEC) -> pd.Series:
    return df["timestamp"] < start + warmup


# Absolute scale floors in each metric's natural unit: an error-rate change
# below 0.5 percentage points or a socket-count change below 1 is never a
# multi-sigma event, however flat the warm-up window was.
METRIC_ABS_FLOOR = {"error": 0.005, "sockets": 0.5, "latency_p50": 1e-3, "latency_p90": 1e-3}
SPREAD_Z = 2 * 1.645   # (q95 - q05) / 3.29 ~ sigma for a normal distribution


def robust_stats(df: pd.DataFrame, cols: list[str], group: str, ref_mask: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per-group median and robust scale. The scale is the largest of:
    1.4826*MAD, 5% of |median|, the q05-q95 spread / 3.29 (catches bursty
    mostly-zero series such as disk I/O where MAD is 0) and a per-metric floor."""
    ref = df[ref_mask]
    g = ref.groupby(group)[cols]
    med = g.median()
    mad = ref[cols].sub(ref[[group]].join(med, on=group)[cols]).abs().groupby(ref[group]).median()
    spread = (g.quantile(0.95) - g.quantile(0.05)) / SPREAD_Z
    floor = pd.DataFrame({c: [METRIC_ABS_FLOOR.get(c, ABS_FLOOR)] * len(med) for c in cols}, index=med.index)
    scale = np.maximum.reduce([MAD_K * mad.reindex_like(med).fillna(0), REL_FLOOR * med.abs().fillna(0),
                               spread.reindex_like(med).fillna(0), floor])
    return med, pd.DataFrame(scale, index=med.index, columns=cols)


def zframe(metrics: pd.DataFrame, start: float, cols: list[str] = CANONICAL_METRICS) -> pd.DataFrame:
    """Robust z for every (timestamp, service, metric) relative to that
    service's own warm-up window. Returns timestamp, service, z_<metric>..."""
    if metrics.empty:
        return pd.DataFrame(columns=["timestamp", "service"] + [f"z_{c}" for c in cols])
    m = metrics.sort_values(["service", "timestamp"]).reset_index(drop=True)
    med, scale = robust_stats(m, cols, "service", reference_mask(m, start))
    med_r = m[["service"]].join(med, on="service")[cols]
    sc_r = m[["service"]].join(scale, on="service")[cols]
    z = ((m[cols] - med_r) / sc_r).clip(-Z_CLIP, Z_CLIP)
    out = m[["timestamp", "service"]].copy()
    for c in cols:
        out[f"z_{c}"] = z[c].values
    out.attrs["median"] = med
    out.attrs["scale"] = scale
    return out


def compress(z: np.ndarray) -> np.ndarray:
    """Signed log compression for model inputs: heavy-tailed z -> ~[-10, 10]."""
    z = np.nan_to_num(z, nan=0.0)
    return np.sign(z) * np.log1p(np.abs(z))


@dataclass
class Episode:
    onset_idx: int
    end_idx: int


def episodes(flags: np.ndarray, m: int = 3, n: int = 6, cooldown: int = 6) -> list[Episode]:
    """Causal m-of-n alerting. An episode starts at the first index where at
    least m of the last n points are flagged, and ends after `cooldown`
    consecutive indices where that condition no longer holds (then re-arms)."""
    flags = np.asarray(flags, dtype=bool)
    if flags.size == 0:
        return []
    csum = np.concatenate([[0], np.cumsum(flags)])
    idx = np.arange(1, flags.size + 1)
    window = csum[idx] - csum[np.maximum(idx - n, 0)]
    cond = window >= m
    eps, in_ep, quiet, onset = [], False, 0, 0
    for i, c in enumerate(cond):
        if not in_ep and c:
            in_ep, onset, quiet = True, i, 0
        elif in_ep:
            quiet = 0 if c else quiet + 1
            if quiet >= cooldown:
                eps.append(Episode(onset, i - cooldown))
                in_ep = False
    if in_ep:
        eps.append(Episode(onset, flags.size - 1))
    return eps
