"""P4.5 Causal path + evidence bundle for an RCA result.

Evidence items carry stable ids (E1, E2, ...) so the agent's explanation can
cite them and the grounding check can verify every claim.
"""
from __future__ import annotations

import networkx as nx
import numpy as np
import pandas as pd

from aiops.contracts import AnomalyEvent, Evidence
from aiops.data.harmonize import CANONICAL_METRICS
from aiops.data.loader import CaseData
from aiops.topology.graph import callers_of

UNITS = {"cpu": "", "mem": " B", "latency_p50": " s", "latency_p90": " s", "throughput": " req/s",
         "error": "", "disk_io": "", "sockets": ""}


def causal_path(g: nx.DiGraph, root: str, affected: list[str]) -> list[str]:
    """Path along call edges from the user-facing entry point (or the earliest
    affected caller) down to the root cause: how the symptom reached users."""
    if root not in g:
        return [root]
    starts = [n for n, d in g.nodes(data=True) if d.get("user_facing")] + [a for a in affected if a != root]
    for s in starts:
        if s in g and s != root:
            try:
                return nx.shortest_path(g, s, root)
            except nx.NetworkXNoPath:
                continue
    return [root]


def _fmt(v: float, metric: str) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "n/a"
    if metric == "mem":
        return f"{v/1e6:.1f} MB"
    if abs(v) >= 100:
        return f"{v:,.0f}{UNITS.get(metric, '')}"
    return f"{v:.3g}{UNITS.get(metric, '')}"


def build_evidence(case: CaseData, ev: pd.DataFrame, g: nx.DiGraph, ranked: list[str], t_a: float,
                   events: list[AnomalyEvent], max_services: int = 3) -> list[Evidence]:
    out: list[Evidence] = []
    m = case.metrics

    def add(**kw):
        out.append(Evidence(evidence_id=f"E{len(out)+1}", **kw))

    for svc in ranked[:max_services]:
        if svc not in ev.index:
            continue
        shifts = ev.loc[svc, [f"shift_{c}" for c in CANONICAL_METRICS]].abs().dropna().sort_values(ascending=False)
        sm = m[m["service"] == svc]
        before = sm[sm["timestamp"] < t_a]
        after = sm[(sm["timestamp"] >= t_a) & (sm["timestamp"] < t_a + 300)]
        for col, val in shifts.head(2).items():
            metric = col.replace("shift_", "")
            if val < 3:
                continue
            b, a = before[metric].median(), after[metric].median()
            direction = "rose" if a > b else "fell"
            add(type="metric", service=svc, timestamp=t_a, value=float(a), baseline=float(b),
                summary=f"{svc} {metric} {direction} from {_fmt(b, metric)} to {_fmt(a, metric)} "
                        f"({val:.0f}x its normal variability)")
        for e in [e for e in events if e.service == svc and e.signal_type == "log" and e.timestamp >= t_a - 120][:2]:
            kind = (e.metric_name or "").split(":")[0].replace("_", " ")
            snippet = e.log_snippets[0][:200] if e.log_snippets else ""
            add(type="log", service=svc, timestamp=e.timestamp, value=e.observed_value, baseline=e.baseline_value,
                summary=f"{svc} log {kind}: {e.observed_value:.0f}/min vs {e.baseline_value:.1f}/min normally - \"{snippet}\"")
        for e in [e for e in events if e.service == svc and e.signal_type == "trace" and e.timestamp >= t_a - 120][:2]:
            what, edge = (e.metric_name or ":").split(":", 1)
            if what == "latency":
                summary = f"calls {edge}: mean latency {e.observed_value:.1f} ms vs {e.baseline_value:.1f} ms normally"
            else:
                summary = f"calls {edge}: error rate {e.observed_value:.1%} vs {e.baseline_value:.1%} normally"
            add(type="trace", service=svc, timestamp=e.timestamp, value=e.observed_value, baseline=e.baseline_value,
                summary=summary)
        if svc in g:
            an = [c for c in callers_of(g, svc) if c in ev.index and ev.at[c, "max_shift"] > 3]
            if an:
                add(type="topology", service=svc,
                    summary=f"{len(an)} anomalous service(s) depend on {svc} directly or indirectly: "
                            f"{', '.join(sorted(an)[:6])}")
        onset = ev.at[svc, "onset"]
        if np.isfinite(onset):
            add(type="metric", service=svc, timestamp=float(onset),
                summary=f"{svc} first deviated at T{onset - t_a:+.0f}s relative to the incident start")
    return out
