"""RCA entry point: case telemetry + anomaly time + detector events -> RCAResult."""
from __future__ import annotations

import numpy as np
import pandas as pd

from aiops.contracts import AnomalyEvent, RCACandidate, RCAResult
from aiops.data.loader import CaseData
from aiops.rca import fault_classifier
from aiops.rca.explain import build_evidence, causal_path
from aiops.rca.features import event_counts, service_shifts
from aiops.rca.methods import ANOMALOUS_SHIFT, METHODS, evidence_features, softmax_confidence
from aiops.topology.graph import case_graph

AMBIGUITY_GAP = 0.10
MIN_TOP_CONFIDENCE = 0.25


def build_evidence_frame(case: CaseData, t_a: float, events: list[AnomalyEvent]) -> pd.DataFrame:
    ev = service_shifts(case, t_a)
    if ev.empty:
        return ev
    counts = event_counts(events, t_a)
    ev = ev.join(counts, how="left")
    for c in ("log_events", "trace_events", "metric_events"):
        ev[c] = ev[c].fillna(0) if c in ev else 0.0
    return ev


def reason_codes(svc: str, ev: pd.DataFrame, feats: pd.DataFrame | None) -> list[str]:
    r = ev.loc[svc]
    codes = []
    if r["max_shift"] > ANOMALOUS_SHIFT:
        codes.append(f"ANOMALOUS_{str(r['top_metric']).upper()}")
    if r["resource_shift"] > ANOMALOUS_SHIFT:
        codes.append("OWN_RESOURCE_SATURATION")
    if feats is not None and svc in feats.index:
        f = feats.loc[svc]
        if f["temporal"] > 0.9:
            codes.append("EARLIEST_ONSET")
        if f["coverage"] > 0.3:
            codes.append("EXPLAINS_DOWNSTREAM_SYMPTOMS")
        if f["victim_penalty"] > 0:
            codes.append("LIKELY_VICTIM_LATENCY_ONLY")
    if r.get("log_events", 0) > 0:
        codes.append("LOG_ANOMALIES")
    if r.get("trace_events", 0) > 0:
        codes.append("TRACE_ANOMALIES")
    return codes


def run_rca(case: CaseData, t_a: float, events: list[AnomalyEvent], incident_id: str = "INC-offline",
            method: str = "evidence", top_k: int = 5, with_explanation: bool = True,
            ev: pd.DataFrame | None = None) -> RCAResult:
    ev = ev if ev is not None else build_evidence_frame(case, t_a, events)
    mods = case.modalities
    limitations = [f"no_{k}" for k, v in mods.items() if not v]
    if ev.empty:
        return RCAResult(incident_id=incident_id, method=method, status="insufficient_evidence", anomaly_time=t_a,
                         candidates=[], confidence=0.0, affected_services=[], evidence_limitations=limitations)
    g = case_graph(case.application, case.edges, case.services)
    feats = evidence_features(ev, g, mods)
    if method == "evidence":
        scores = METHODS["evidence"](ev, g, mods, feats=feats)
        conf = softmax_confidence(scores, temperature=1.0)
    else:
        scores = METHODS[method](ev, g)
        conf = softmax_confidence({k: float(np.log1p(max(v, 0) * (1e3 if method == "pagerank" else 1)))
                                   for k, v in scores.items()}, temperature=0.5)
    ranked = sorted(scores, key=lambda s: -scores[s])
    affected = [s for s in ev.sort_values("onset").index if ev.at[s, "max_shift"] > ANOMALOUS_SHIFT]
    candidates = [RCACandidate(rank=i + 1, service=s, score=float(scores[s]), confidence=float(conf[s]),
                               reason_codes=reason_codes(s, ev, feats),
                               features={k: round(float(v), 4) for k, v in feats.loc[s].items()})
                  for i, s in enumerate(ranked[:top_k])]
    top_conf = candidates[0].confidence if candidates else 0.0
    gap = top_conf - (candidates[1].confidence if len(candidates) > 1 else 0.0)
    if ev["max_shift"].max() < ANOMALOUS_SHIFT:
        status = "insufficient_evidence"
    elif top_conf < MIN_TOP_CONFIDENCE or gap < AMBIGUITY_GAP:
        status = "ambiguous"
    else:
        status = "completed"
    ft, ft_conf = fault_classifier.predict(ev, ranked[0]) if ranked else (None, None)
    result = RCAResult(incident_id=incident_id, method=method, status=status, anomaly_time=t_a,
                       candidates=candidates, confidence=top_conf, affected_services=affected,
                       evidence_limitations=limitations, predicted_fault_type=ft, fault_type_confidence=ft_conf)
    if with_explanation and ranked:
        result.causal_path = causal_path(g, ranked[0], affected)
        result.evidence = build_evidence(case, ev, g, ranked, t_a, events)
    return result
