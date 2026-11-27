"""P2.2 Isolation Forest and P2.3 LSTM autoencoder detectors.

Both are trained per application on NORMAL data only (train-split cases,
after warm-up and before the injected fault) and thresholded on the
validation split (aiops.detection.train).

Isolation Forest: random trees isolate points; anomalies need fewer splits.
    raw = -score_samples(x)  (higher = more anomalous)
LSTM-AE: encoder LSTM compresses a 2-min window, decoder LSTM reconstructs it;
    raw = mean squared reconstruction error (unseen patterns reconstruct badly)

Exceedance ratio r = (raw - normal_median) / (threshold - normal_median);
score = 1 - 2^-r (0.5 exactly at threshold).
"""
from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd

from aiops import config
from aiops.contracts import AnomalyEvent
from aiops.detection.base import episodes, score_from_ratio
from aiops.detection.features import SEQ_LEN, ZCOLS, point_matrix, sequences

MODELS = config.MODELS_DIR


# ---------------------------------------------------------------- Isolation Forest
def iforest_path(app: str):
    return MODELS / f"iforest_{app}.joblib"


def iforest_raw(model, zf: pd.DataFrame) -> np.ndarray:
    if zf.empty:
        return np.zeros(0)
    return -model.score_samples(point_matrix(zf))


# ---------------------------------------------------------------- LSTM autoencoder
def _torch():
    import torch
    from torch import nn
    return torch, nn


def build_lstm_ae(n_features: int = len(ZCOLS), hidden: int = 32):
    torch, nn = _torch()

    class LSTMAE(nn.Module):
        def __init__(self):
            super().__init__()
            self.enc = nn.LSTM(n_features, hidden, batch_first=True)
            self.dec = nn.LSTM(hidden, hidden, batch_first=True)
            self.out = nn.Linear(hidden, n_features)

        def forward(self, x):
            _, (h, _) = self.enc(x)
            rep = h[-1].unsqueeze(1).repeat(1, x.shape[1], 1)
            y, _ = self.dec(rep)
            return self.out(y)

    return LSTMAE()


def lstm_path(app: str):
    return MODELS / f"lstm_ae_{app}.pt"


def load_lstm(app: str):
    torch, _ = _torch()
    p = lstm_path(app)
    if not p.exists():
        return None
    model = build_lstm_ae()
    model.load_state_dict(torch.load(p, map_location="cpu"))
    model.eval()
    return model


def lstm_raw(model, zf: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Returns (raw error per window, zf row index of each window's last step)."""
    torch, _ = _torch()
    X, rows = sequences(zf, SEQ_LEN)
    if len(X) == 0:
        return np.zeros(0), rows
    errs = []
    with torch.no_grad():
        for i in range(0, len(X), 4096):
            xb = torch.from_numpy(X[i:i + 4096])
            errs.append(((model(xb) - xb) ** 2).mean(dim=(1, 2)).numpy())
    return np.concatenate(errs), rows


# ---------------------------------------------------------------- shared
def load_params() -> dict:
    p = MODELS / "detection_params.json"
    return json.loads(p.read_text()) if p.exists() else {}


def events_from_raw(name: str, zf: pd.DataFrame, raw: np.ndarray, rows: np.ndarray, threshold: float,
                    normal_median: float, m: int, n: int, after: float | None, case_id: str | None) -> list[AnomalyEvent]:
    if len(raw) == 0:
        return []
    denom = max(threshold - normal_median, 1e-9)
    frame = pd.DataFrame({"row": rows, "raw": raw})
    frame["service"] = zf["service"].to_numpy()[rows]
    frame["timestamp"] = zf["timestamp"].to_numpy()[rows]
    zabs = np.abs(np.nan_to_num(zf[ZCOLS].to_numpy(dtype=float)))
    events = []
    for service, g in frame.sort_values(["service", "timestamp"]).groupby("service"):
        flags = g["raw"].to_numpy() > threshold
        for ep in episodes(flags, m=m, n=n):
            r = g.iloc[ep.onset_idx]
            if after is not None and r.timestamp < after:
                continue
            zrow = zabs[int(r.row)]
            top = int(np.argmax(zrow))
            metric = ZCOLS[top][2:]
            events.append(AnomalyEvent(
                case_id=case_id, timestamp=float(r.timestamp), service=service, signal_type="metric",
                detector=name, metric_name=metric, deviation=float(zf[ZCOLS[top]].to_numpy()[int(r.row)]),
                score=float(score_from_ratio((r.raw - normal_median) / denom)),
            ))
    return events
