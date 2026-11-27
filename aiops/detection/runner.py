"""P2.6 Detection runner: runs the enabled detectors on a case (optionally
only on data visible up to `until`, for live replay) and returns
severity-tagged AnomalyEvents sorted by time.

Detector parameters (thresholds, persistence) come from
artifacts/models/detection_params.json, written by aiops.detection.train
after tuning on the validation split; built-in defaults are used otherwise.
"""
from __future__ import annotations

from functools import lru_cache

import joblib
import numpy as np

from aiops import config
from aiops.contracts import AnomalyEvent
from aiops.data.loader import CaseData
from aiops.detection import logs as log_det
from aiops.detection import severity, traces as trace_det, zscore
from aiops.detection.base import zframe
from aiops.detection.learned import (events_from_raw, iforest_path, iforest_raw, load_lstm, load_params,
                                     lstm_raw)
from aiops.topology.graph import app_graph

ALL_DETECTORS = ("zscore", "iforest", "lstm_ae", "logs", "traces")

DEFAULTS = {
    "zscore": {"k": zscore.DEFAULT_K, "m": 3, "n": 6},
    "logs": {"alpha": log_det.ALPHA},
    "traces": {"k": trace_det.LAT_K},
    "iforest": {"m": 3, "n": 6},
    "lstm_ae": {"m": 3, "n": 6},
}


@lru_cache(maxsize=1)
def params() -> dict:
    p = {k: dict(v) for k, v in DEFAULTS.items()}
    for det, vals in load_params().items():
        p.setdefault(det, {}).update(vals)
    return p


@lru_cache(maxsize=None)
def _iforest(app: str):
    path = iforest_path(app)
    return joblib.load(path) if path.exists() else None


@lru_cache(maxsize=None)
def _lstm(app: str):
    return load_lstm(app)


def trigger_detectors() -> set[str]:
    """Detectors allowed to OPEN an incident (chosen on the validation split
    by aiops.detection.train.tune_ensemble). The others only add evidence."""
    return set(params().get("ensemble", {}).get("trigger_detectors", ["zscore"]))


def onset_lag(event: AnomalyEvent, app: str) -> float:
    """How long after the real deviation an event of this detector fires:
    (m - 1) points of persistence for metric detectors, one bucket for the
    minute-level log/trace detectors. Used to back-date incident start."""
    p = params()
    if event.detector in ("logs", "traces"):
        return 60.0
    cfg = p.get(event.detector, {})
    m = cfg.get(app, {}).get("m", cfg.get("m", 3)) if isinstance(cfg.get(app), dict) else cfg.get("m", 3)
    return (m - 1) * config.DETECT_STEP_SEC


def estimated_onset(incident, app: str) -> float:
    """Best estimate of when the incident really began. Info-level events are
    ignored when stronger ones exist: a weak blip that merely happened to be
    close in time and topology must not drag the onset (and so the RCA
    baseline window) earlier."""
    trig = trigger_detectors()
    strong = [e for e in incident.events if e.detector in trig and e.severity != "info"] or              [e for e in incident.events if e.detector in trig] or              [e for e in incident.events if e.severity != "info"] or incident.events
    return min(e.timestamp - onset_lag(e, app) for e in strong)


def available_detectors(app: str) -> list[str]:
    p = params()
    out = ["zscore", "logs", "traces"]
    if _iforest(app) is not None and "threshold" in p.get("iforest", {}).get(app, {}):
        out.append("iforest")
    if _lstm(app) is not None and "threshold" in p.get("lstm_ae", {}).get(app, {}):
        out.append("lstm_ae")
    return out


def run_detection(case: CaseData, until: float | None = None, detectors: list[str] | None = None,
                  overrides: dict | None = None, zf=None) -> list[AnomalyEvent]:
    app = case.application
    visible = case.window(case.start, until) if until is not None else case
    p = params()
    if overrides:
        p = {k: {**p.get(k, {}), **v} for k, v in {**p, **overrides}.items()}
    dets = [d for d in (detectors or available_detectors(app)) if d in ALL_DETECTORS]
    start = case.start
    after = start + config.WARMUP_SEC
    cid = case.case_id
    events: list[AnomalyEvent] = []

    need_z = any(d in dets for d in ("zscore", "iforest", "lstm_ae"))
    if need_z and zf is None:
        zf = zframe(visible.metrics, start)

    if "zscore" in dets:
        z = p["zscore"]
        events += zscore.detect(zf, visible.metrics, k=z["k"], m=z["m"], n=z["n"], after=after, case_id=cid)
    if "iforest" in dets and _iforest(app) is not None and not zf.empty:
        cfg = {**p["iforest"], **p["iforest"].get(app, {})}
        raw = iforest_raw(_iforest(app), zf)
        events += events_from_raw("iforest", zf, raw, np.arange(len(raw)), cfg["threshold"], cfg["normal_median"],
                                  cfg["m"], cfg["n"], after, cid)
    if "lstm_ae" in dets and _lstm(app) is not None and not zf.empty:
        cfg = {**p["lstm_ae"], **p["lstm_ae"].get(app, {})}
        raw, rows = lstm_raw(_lstm(app), zf)
        events += events_from_raw("lstm_ae", zf, raw, rows, cfg["threshold"], cfg["normal_median"],
                                  cfg["m"], cfg["n"], after, cid)
    if "logs" in dets:
        events += log_det.detect(visible.log_templates, visible.logs, app, start, after=after, case_id=cid,
                                 alpha=p["logs"]["alpha"])
    if "traces" in dets:
        events += trace_det.detect(visible.edges, start, after=after, case_id=cid, k=p["traces"]["k"])

    g = app_graph(app)
    user_facing = {n for n, d in g.nodes(data=True) if d.get("user_facing")}
    events = severity.assign(events, user_facing)
    return sorted(events, key=lambda e: (e.timestamp, -e.score))
