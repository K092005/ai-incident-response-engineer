"""Feature matrices for the learned detectors (Isolation Forest, LSTM-AE).

Each row = one (service, 10 s timestamp); features = signed-log-compressed
robust z of the 8 canonical metrics relative to the service's own warm-up
window. Normalising per service and per case is what lets ONE model per
application work across services with very different scales and across the
RE1/RE2/RE3 generations.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from aiops import config
from aiops.data.harmonize import CANONICAL_METRICS
from aiops.detection.base import compress

ZCOLS = [f"z_{c}" for c in CANONICAL_METRICS]
SEQ_LEN = 12          # 12 x 10 s = 2 min windows for the LSTM-AE


def point_matrix(zf: pd.DataFrame) -> np.ndarray:
    return compress(zf[ZCOLS].to_numpy(dtype=float)).astype(np.float32)


def sequences(zf: pd.DataFrame, seq_len: int = SEQ_LEN) -> tuple[np.ndarray, np.ndarray]:
    """Sliding windows per service. Returns (X[N, T, F], row_index[N]) where
    row_index points at the zf row of the LAST step of each window (causal)."""
    X = point_matrix(zf)
    out, rows = [], []
    for _, idx in zf.groupby("service").groups.items():
        idx = np.asarray(idx)
        if len(idx) < seq_len:
            continue
        sub = X[idx]
        win = np.lib.stride_tricks.sliding_window_view(sub, (seq_len, sub.shape[1]))[:, 0]
        out.append(win)
        rows.append(idx[seq_len - 1:])
    if not out:
        return np.zeros((0, seq_len, len(ZCOLS)), np.float32), np.zeros(0, int)
    return np.concatenate(out).astype(np.float32), np.concatenate(rows)


def normal_mask(zf: pd.DataFrame, start: float, fault_time: float) -> np.ndarray:
    """Rows strictly after warm-up and before the injected fault (TRAIN cases only)."""
    t = zf["timestamp"].to_numpy()
    return (t >= start + config.WARMUP_SEC) & (t < fault_time)
