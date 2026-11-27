"""P4.6 Fault-type classifier.

Given the (predicted) root-cause service, classify WHAT went wrong from how
its own telemetry moved: gradient-boosted trees over the signed, log-compressed
metric shifts (+ whether logs / traces flagged it). Typical signatures:
cpu -> cpu up; mem -> memory climbs; disk -> disk I/O up; delay -> latency up
with CPU flat; loss -> errors/retries; socket -> socket count up.
Trained on RE1 + RE2 TRAIN cases only (RE3's f1-f5 codes are undocumented).
"""
from __future__ import annotations

from functools import lru_cache

import joblib
import numpy as np
import pandas as pd

from aiops import config
from aiops.data.harmonize import CANONICAL_METRICS

FEATURES = [f"shift_{c}" for c in CANONICAL_METRICS] + [f"nsigma_{c}" for c in CANONICAL_METRICS] + \
           ["log_flag", "trace_flag"]


def model_path():
    return config.MODELS_DIR / "fault_classifier.joblib"


def feature_row(ev: pd.DataFrame, service: str) -> pd.DataFrame:
    if service not in ev.index:
        return pd.DataFrame([dict.fromkeys(FEATURES, np.nan)])
    r = ev.loc[service]
    row = {}
    for c in CANONICAL_METRICS:
        for kind in ("shift", "nsigma"):
            v = r.get(f"{kind}_{c}", np.nan)
            row[f"{kind}_{c}"] = np.sign(v) * np.log1p(abs(v)) if pd.notna(v) else np.nan
    row["log_flag"] = float(r.get("log_events", 0) > 0)
    row["trace_flag"] = float(r.get("trace_events", 0) > 0)
    return pd.DataFrame([row])[FEATURES]


@lru_cache(maxsize=1)
def _model():
    p = model_path()
    return joblib.load(p) if p.exists() else None


def predict(ev: pd.DataFrame, service: str) -> tuple[str | None, float | None]:
    model = _model()
    if model is None:
        return None, None
    proba = model.predict_proba(feature_row(ev, service))[0]
    i = int(np.argmax(proba))
    return str(model.classes_[i]), float(proba[i])
