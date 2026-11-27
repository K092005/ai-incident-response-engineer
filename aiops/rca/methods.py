"""P4.2-P4.4 Root-cause ranking methods. Each takes the per-service evidence
frame from rca.features (+ graph) and returns {service: score} (higher = more
likely root cause).

  nsigma    - max |mean shift| / std_before over the service's metrics
  baro      - max |median shift| / robust scale (BARO-style, robust to outliers)
  pagerank  - personalised PageRank on the call graph (MicroRCA / MonitorRank style)
  evidence  - interpretable evidence features combined by a logistic
              regression trained on the TRAIN split (aiops.rca.train)
"""
from __future__ import annotations

import json
from functools import lru_cache

import joblib
import networkx as nx
import numpy as np
import pandas as pd

from aiops import config
from aiops.topology.graph import callers_of

ANOMALOUS_SHIFT = 3.0          # a service "is anomalous" for coverage/consistency when max_shift > this


def nsigma(ev: pd.DataFrame, g=None) -> dict[str, float]:
    return ev["max_nsigma"].to_dict()


def baro(ev: pd.DataFrame, g=None) -> dict[str, float]:
    return ev["max_shift"].to_dict()


def pagerank(ev: pd.DataFrame, g: nx.DiGraph, alpha: float = 0.85, back_w: float = 0.3) -> dict[str, float]:
    """Walker teleports to services proportionally to their anomaly, moves
    caller -> callee (towards dependencies, i.e. against fault propagation),
    with weak backward edges and anomaly-weighted self-loops."""
    services = [s for s in ev.index if s in g]
    if not services:
        return {}
    anom = np.log1p(ev.loc[services, "max_shift"].clip(lower=0))
    a = (anom / anom.max()).fillna(0) if anom.max() > 0 else anom * 0 + 1.0
    w = nx.DiGraph()
    w.add_nodes_from(services)
    sub = g.subgraph(services)
    for u, v in sub.edges:
        wt = 0.1 + float(a[v])            # move towards anomalous dependencies
        w.add_edge(u, v, weight=wt)
        bw = back_w * (0.1 + float(a[u]))
        if w.has_edge(v, u):
            w[v][u]["weight"] += bw
        else:
            w.add_edge(v, u, weight=bw)
    for s in services:
        w.add_edge(s, s, weight=float(a[s]) + 1e-3)
    pers = {s: float(a[s]) + 1e-6 for s in services}
    pr = nx.pagerank(w, alpha=alpha, personalization=pers, weight="weight", max_iter=200)
    return {s: pr.get(s, 0.0) for s in ev.index}


# ------------------------------------------------------------------ evidence-weighted
EVIDENCE_FEATURES = ["severity", "severity_rank", "temporal", "precedence", "coverage", "consistency",
                     "cross_signal", "victim_penalty", "pagerank"]


def evidence_features(ev: pd.DataFrame, g: nx.DiGraph, modalities: dict) -> pd.DataFrame:
    f = pd.DataFrame(index=ev.index)
    ms = ev["max_shift"].clip(lower=0)
    f["severity"] = np.log1p(ms)
    f["severity_rank"] = 1.0 - (ms.rank(ascending=False, method="min") - 1) / max(len(ms) - 1, 1)

    onset = ev["onset"].replace(np.inf, np.nan)
    first = onset.min()
    f["temporal"] = np.exp(-(onset - first).clip(lower=0) / 60.0).fillna(0) if pd.notna(first) else 0.0

    anomalous = set(ev.index[ms > ANOMALOUS_SHIFT])
    prec, cov, cons = {}, {}, {}
    for s in ev.index:
        callers = callers_of(g, s) & set(ev.index) if s in g else set()
        direct = set(g.predecessors(s)) & set(ev.index) if s in g else set()
        an_callers = callers & anomalous
        # precedence: of the anomalous services that call s, how many went anomalous no earlier than s
        if an_callers and np.isfinite(ev.at[s, "onset"]):
            prec[s] = np.mean([ev.at[c, "onset"] >= ev.at[s, "onset"] for c in an_callers])
        else:
            prec[s] = 0.5
        others = anomalous - {s}
        cov[s] = len(an_callers) / len(others) if others else 0.0
        cons[s] = len(direct & anomalous) / len(direct) if direct else 0.0
    f["precedence"] = pd.Series(prec)
    f["coverage"] = pd.Series(cov)
    f["consistency"] = pd.Series(cons)

    n_mod = 1 + int(modalities.get("logs", False)) + int(modalities.get("traces", False))
    cross = (ms > ANOMALOUS_SHIFT).astype(float)
    if "log_events" in ev:
        cross += (ev["log_events"] > 0).astype(float) * modalities.get("logs", False)
    if "trace_events" in ev:
        cross += (ev["trace_events"] > 0).astype(float) * modalities.get("traces", False)
    f["cross_signal"] = cross / n_mod
    # a pure victim: latency up, own resources and errors flat
    f["victim_penalty"] = ((ev["latency_shift"] > ANOMALOUS_SHIFT) &
                           (ev["resource_shift"] < ANOMALOUS_SHIFT / 2) &
                           (ev["error_shift"].abs() < ANOMALOUS_SHIFT / 2)).astype(float)
    pr = pd.Series(pagerank(ev, g))
    f["pagerank"] = (pr / pr.max()).reindex(ev.index).fillna(0) if len(pr) and pr.max() > 0 else 0.0
    return f[EVIDENCE_FEATURES].fillna(0)


def evidence_model_path():
    return config.MODELS_DIR / "rca_evidence_lr.joblib"


@lru_cache(maxsize=1)
def _evidence_model():
    p = evidence_model_path()
    return joblib.load(p) if p.exists() else None


DEFAULT_WEIGHTS = {"severity": 1.0, "severity_rank": 1.0, "temporal": 0.5, "precedence": 0.5, "coverage": 0.5,
                   "consistency": 0.3, "cross_signal": 0.5, "victim_penalty": -0.5, "pagerank": 0.5}


def evidence(ev: pd.DataFrame, g: nx.DiGraph, modalities: dict | None = None,
             feats: pd.DataFrame | None = None) -> dict[str, float]:
    feats = feats if feats is not None else evidence_features(ev, g, modalities or {})
    model = _evidence_model()
    if model is not None:
        s = model.decision_function(feats[EVIDENCE_FEATURES].to_numpy())
    else:
        s = feats[EVIDENCE_FEATURES].to_numpy() @ np.array([DEFAULT_WEIGHTS[k] for k in EVIDENCE_FEATURES])
    return dict(zip(feats.index, map(float, s)))


def learned_weights() -> dict[str, float] | None:
    model = _evidence_model()
    if model is None:
        return None
    lr = model.named_steps["lr"]
    scaler = model.named_steps["scale"]
    return {k: float(c / s) for k, c, s in zip(EVIDENCE_FEATURES, lr.coef_[0], scaler.scale_)}


METHODS = {"nsigma": nsigma, "baro": baro, "pagerank": pagerank, "evidence": evidence}


def softmax_confidence(scores: dict[str, float], temperature: float = 1.0) -> dict[str, float]:
    if not scores:
        return {}
    v = np.array(list(scores.values()), dtype=float)
    v = (v - v.max()) / temperature
    p = np.exp(v)
    p /= p.sum()
    return dict(zip(scores.keys(), p.tolist()))


def dump_weights_json() -> str:
    return json.dumps(learned_weights() or DEFAULT_WEIGHTS, indent=1)
