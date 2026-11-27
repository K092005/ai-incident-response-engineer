"""Train and tune every detector. Writes artifacts/models/:

  iforest_<app>.joblib, lstm_ae_<app>.pt      learned models (TRAIN split, normal periods only)
  log_known_normal_<app>.json                 templates seen in TRAIN normal periods
  detection_params.json                       thresholds / persistence tuned on VAL
  detection_tuning.json                       full tuning grids (for the report)

Objective on validation: balanced accuracy = (recall + (1 - false-alarm case
rate)) / 2, ties broken by lower median delay. The TEST split is never touched.

Usage: python -m aiops.detection.train [zscore iforest lstm_ae logs traces]
"""
from __future__ import annotations

import json
import sys
import time

import joblib
import numpy as np
import pandas as pd

from aiops import config
from aiops.data import labels as L
from aiops.data.loader import load_case
from aiops.detection import logs as log_det
from aiops.detection import traces as trace_det
from aiops.detection import zscore
from aiops.detection.base import zframe
from aiops.detection.features import normal_mask, point_matrix, sequences
from aiops.detection.learned import (build_lstm_ae, events_from_raw, iforest_path, iforest_raw, lstm_path,
                                     lstm_raw)
from aiops.eval.detection_eval import case_outcome, summarize

RNG = np.random.default_rng(20261009)
PARAMS_PATH = config.MODELS_DIR / "detection_params.json"
TUNING_PATH = config.MODELS_DIR / "detection_tuning.json"
APPS = ["online-boutique", "sock-shop", "train-ticket"]
PERSISTENCE = [(3, 6), (6, 9), (9, 12)]


def _load_json(p):
    return json.loads(p.read_text()) if p.exists() else {}


def _save(det: str, params: dict, tuning) -> None:
    allp = _load_json(PARAMS_PATH)
    allp[det] = params
    PARAMS_PATH.write_text(json.dumps(allp, indent=1))
    allt = _load_json(TUNING_PATH)
    allt[det] = tuning
    TUNING_PATH.write_text(json.dumps(allt, indent=1, default=str))


class Cache:
    """zframes for a split, computed once."""
    def __init__(self, split: str):
        self.ids = L.cases_in(split)
        self.items = {}
        for cid in self.ids:
            c = load_case(cid)
            self.items[cid] = (c, zframe(c.metrics, c.start), L.label(cid))

    def by_app(self, app):
        return {cid: v for cid, v in self.items.items() if v[0].application == app}


def _score(items: dict, run) -> dict:
    rows = []
    for cid, (c, zf, lab) in items.items():
        r = case_outcome(run(cid, c, zf), c, float(lab["fault_start_time"]), lab["root_cause_service"])
        rows.append(r)
    return summarize(pd.DataFrame(rows))


def _best(grid: list[dict]) -> dict:
    return max(grid, key=lambda g: (g["result"]["balanced_accuracy"], -(g["result"]["median_delay_sec"] or 1e9)))


# --------------------------------------------------------------------------- z-score
def tune_zscore(val: Cache) -> None:
    grid = []
    for k in [6, 8, 10, 15, 20, 25]:
        for m, n in PERSISTENCE:
            res = _score(val.items, lambda cid, c, zf: zscore.detect(zf, c.metrics, k=k, m=m, n=n,
                                                                    after=c.start + config.WARMUP_SEC))
            grid.append({"k": k, "m": m, "n": n, "result": res})
            print(f"  zscore k={k} m={m} n={n}: {res['balanced_accuracy']} (recall {res['recall']}, FA {res['false_alarm_case_rate']})", flush=True)
    b = _best(grid)
    _save("zscore", {"k": b["k"], "m": b["m"], "n": b["n"]}, grid)
    print("zscore best:", b)


# --------------------------------------------------------------------------- learned models
def _normal_rows(train: Cache, app: str, cap: int) -> np.ndarray:
    X = []
    for cid, (c, zf, lab) in train.by_app(app).items():
        mask = normal_mask(zf, c.start, float(lab["fault_start_time"]))
        if mask.any():
            X.append(point_matrix(zf[mask]))
    X = np.concatenate(X)
    if len(X) > cap:
        X = X[RNG.choice(len(X), cap, replace=False)]
    return X


def _normal_sequences(train: Cache, app: str, cap: int) -> np.ndarray:
    S = []
    for cid, (c, zf, lab) in train.by_app(app).items():
        X, rows = sequences(zf)
        if len(X):
            last_t = zf["timestamp"].to_numpy()[rows]
            S.append(X[last_t < float(lab["fault_start_time"])])
    S = np.concatenate(S)
    if len(S) > cap:
        S = S[RNG.choice(len(S), cap, replace=False)]
    return S


def _tune_threshold(name: str, val_items: dict, raw_fn, normal_median: float) -> tuple[dict, list]:
    """Candidate thresholds = high quantiles of the raw score on VAL normal rows."""
    raws = {cid: raw_fn(zf) for cid, (c, zf, lab) in val_items.items()}
    normal_vals = []
    for cid, (c, zf, lab) in val_items.items():
        raw, rows = raws[cid]
        t = zf["timestamp"].to_numpy()[rows]
        normal_vals.append(raw[(t >= c.start + config.WARMUP_SEC) & (t < float(lab["fault_start_time"]))])
    normal_vals = np.concatenate(normal_vals)
    grid = []
    for q in [0.99, 0.995, 0.999, 0.9995, 0.9999]:
        thr = float(np.quantile(normal_vals, q))
        for m, n in PERSISTENCE:
            res = _score(val_items, lambda cid, c, zf: events_from_raw(
                name, zf, raws[cid][0], raws[cid][1], thr, normal_median, m, n, c.start + config.WARMUP_SEC, cid))
            grid.append({"quantile": q, "threshold": thr, "m": m, "n": n, "result": res})
    b = _best(grid)
    return {"threshold": b["threshold"], "normal_median": normal_median, "m": b["m"], "n": b["n"],
            "quantile": b["quantile"]}, grid


def train_iforest(train: Cache, val: Cache) -> None:
    from sklearn.ensemble import IsolationForest
    params, tuning = {}, {}
    for app in APPS:
        t0 = time.time()
        X = _normal_rows(train, app, cap=200_000)
        model = IsolationForest(n_estimators=200, max_samples=512, random_state=0, n_jobs=-1).fit(X)
        joblib.dump(model, iforest_path(app))
        normal_median = float(np.median(-model.score_samples(X[:50_000])))
        p, grid = _tune_threshold("iforest", val.by_app(app),
                                  lambda zf: (iforest_raw(model, zf), np.arange(len(zf))), normal_median)
        params[app], tuning[app] = p, grid
        best = _best(grid)["result"]
        print(f"  iforest {app}: trained on {len(X)} rows, val BA {best['balanced_accuracy']} ({time.time()-t0:.0f}s)", flush=True)
    _save("iforest", params, tuning)


def train_lstm(train: Cache, val: Cache, epochs: int = 8) -> None:
    import torch
    torch.manual_seed(0)
    params, tuning = {}, {}
    for app in APPS:
        t0 = time.time()
        S = torch.from_numpy(_normal_sequences(train, app, cap=120_000))
        model = build_lstm_ae()
        opt = torch.optim.Adam(model.parameters(), lr=1e-3)
        model.train()
        for ep in range(epochs):
            perm = torch.randperm(len(S))
            total = 0.0
            for i in range(0, len(S), 512):
                xb = S[perm[i:i + 512]]
                loss = ((model(xb) - xb) ** 2).mean()
                opt.zero_grad()
                loss.backward()
                opt.step()
                total += loss.item() * len(xb)
            print(f"    lstm {app} epoch {ep+1}/{epochs} loss {total/len(S):.4f}", flush=True)
        model.eval()
        torch.save(model.state_dict(), lstm_path(app))
        with torch.no_grad():
            sample = S[:20_000]
            normal_median = float(((model(sample) - sample) ** 2).mean(dim=(1, 2)).median())
        p, grid = _tune_threshold("lstm_ae", val.by_app(app), lambda zf: lstm_raw(model, zf), normal_median)
        params[app], tuning[app] = p, grid
        best = _best(grid)["result"]
        print(f"  lstm_ae {app}: trained on {len(S)} windows, val BA {best['balanced_accuracy']} ({time.time()-t0:.0f}s)", flush=True)
    _save("lstm_ae", params, tuning)


# --------------------------------------------------------------------------- logs / traces
def build_known_normal(train: Cache) -> None:
    for app in APPS:
        known = set()
        for cid, (c, zf, lab) in train.by_app(app).items():
            lt = c.log_templates
            if lt.empty:
                continue
            known |= set(lt.loc[lt["timestamp"] + 60 <= float(lab["fault_start_time"]), "event_id"].astype(str))
        (config.MODELS_DIR / f"log_known_normal_{app}.json").write_text(json.dumps(sorted(known)))
        print(f"  known-normal log templates {app}: {len(known)}")
    log_det.known_normal.cache_clear()


def tune_logs(val: Cache) -> None:
    items = {cid: v for cid, v in val.items.items() if not v[0].log_templates.empty}
    grid = []
    for alpha in [1e-4, 1e-6, 1e-8, 1e-10]:
        res = _score(items, lambda cid, c, zf: log_det.detect(c.log_templates, c.logs, c.application, c.start,
                                                              after=c.start + config.WARMUP_SEC, alpha=alpha))
        grid.append({"alpha": alpha, "result": res})
        print(f"  logs alpha={alpha}: {res}", flush=True)
    b = _best(grid)
    _save("logs", {"alpha": b["alpha"]}, grid)


def tune_traces(val: Cache) -> None:
    items = {cid: v for cid, v in val.items.items() if not v[0].edges.empty}
    grid = []
    for k in [4, 6, 8, 12, 20]:
        res = _score(items, lambda cid, c, zf: trace_det.detect(c.edges, c.start, after=c.start + config.WARMUP_SEC, k=k))
        grid.append({"k": k, "result": res})
        print(f"  traces k={k}: {res}", flush=True)
    b = _best(grid)
    _save("traces", {"k": b["k"]}, grid)


def tune_ensemble(val: Cache) -> None:
    """Choose which detectors may OPEN an incident (all detectors still feed
    evidence to RCA). Every non-empty subset is scored on VAL."""
    from itertools import combinations
    from aiops.detection.runner import params, run_detection
    params.cache_clear()
    dets = ["zscore", "iforest", "lstm_ae", "logs", "traces"]
    per = {cid: {d: run_detection(c, detectors=[d], zf=zf) for d in dets} for cid, (c, zf, lab) in val.items.items()}
    grid = []
    for r in range(1, len(dets) + 1):
        for combo in combinations(dets, r):
            res = _score(val.items, lambda cid, c, zf: [e for d in combo for e in per[cid][d]])
            grid.append({"trigger_detectors": list(combo), "result": res})
    b = _best(grid)
    for g in sorted(grid, key=lambda g: -g["result"]["balanced_accuracy"])[:5]:
        print(f"  trigger {g['trigger_detectors']}: {g['result']}", flush=True)
    _save("ensemble", {"trigger_detectors": b["trigger_detectors"]}, grid)


if __name__ == "__main__":
    which = sys.argv[1:] or ["zscore", "iforest", "lstm_ae", "logs", "traces", "ensemble"]
    t0 = time.time()
    val = Cache("val")
    train = Cache("train") if any(w in which for w in ("iforest", "lstm_ae", "logs")) else None
    print(f"loaded caches ({time.time()-t0:.0f}s)", flush=True)
    if "zscore" in which:
        tune_zscore(val)
    if "iforest" in which:
        train_iforest(train, val)
    if "lstm_ae" in which:
        train_lstm(train, val)
    if "logs" in which:
        build_known_normal(train)
        tune_logs(val)
    if "traces" in which:
        tune_traces(val)
    if "ensemble" in which:
        tune_ensemble(val)
    print(f"done ({time.time()-t0:.0f}s)")
