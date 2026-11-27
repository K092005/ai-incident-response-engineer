"""P3.1 Alert deduplication and incident grouping.

1. Dedup   - events with the same fingerprint (service:signal:metric) within
             DEDUP_SEC of the previous kept one are collapsed into it
             (count += 1, keep max score / severity).
2. Group   - union-find: two events belong to the same incident when they are
             within WINDOW_SEC of each other AND their services are the same
             or within MAX_HOPS hops in the dependency graph (or either service
             is unknown to the graph). Connected components = incidents.
"""
from __future__ import annotations

import networkx as nx

from aiops.contracts import SEVERITY_ORDER, AnomalyEvent, Incident
from aiops.topology.graph import hop_distance

DEDUP_SEC = 300
WINDOW_SEC = 300
MAX_HOPS = 2


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def dedup(events: list[AnomalyEvent], window: float = DEDUP_SEC) -> list[AnomalyEvent]:
    kept: list[AnomalyEvent] = []
    last: dict[str, AnomalyEvent] = {}
    for e in sorted(events, key=lambda x: x.timestamp):
        prev = last.get(e.fingerprint)
        if prev is not None and e.timestamp - prev.timestamp <= window:
            prev.count += e.count
            if e.score > prev.score:
                prev.score = e.score
            if SEVERITY_ORDER[e.severity] > SEVERITY_ORDER[prev.severity]:
                prev.severity = e.severity
            prev.log_snippets = (prev.log_snippets + [s for s in e.log_snippets if s not in prev.log_snippets])[:5]
            continue
        e = e.model_copy(deep=True)
        kept.append(e)
        last[e.fingerprint] = e
    return kept


def correlate(events: list[AnomalyEvent], application: str, graph: nx.DiGraph, case_id: str | None = None,
              window: float = WINDOW_SEC, max_hops: int = MAX_HOPS,
              trigger: set[str] | None = None) -> list[Incident]:
    """`trigger`: detectors allowed to open an incident. A group containing no
    trigger-detector event is kept for the record but capped at severity
    'info', so it is not investigated."""
    n_raw = len(events)
    ev = dedup(events)
    if not ev:
        return []
    uf = _UF(len(ev))
    dist_cache: dict[tuple, int | None] = {}
    for j in range(len(ev)):
        for i in range(j - 1, -1, -1):
            if ev[j].timestamp - ev[i].timestamp > window:
                break
            a, b = ev[i].service, ev[j].service
            if a == b:
                uf.union(i, j)
                continue
            key = (a, b) if a < b else (b, a)
            if key not in dist_cache:
                dist_cache[key] = hop_distance(graph, a, b) if (a in graph and b in graph) else -1
            d = dist_cache[key]
            if d == -1 or (d is not None and d <= max_hops):
                uf.union(i, j)
    groups: dict[int, list[AnomalyEvent]] = {}
    for i, e in enumerate(ev):
        groups.setdefault(uf.find(i), []).append(e)

    incidents = []
    for members in groups.values():
        members.sort(key=lambda e: e.timestamp)
        first_seen: dict[str, float] = {}
        for e in members:
            first_seen.setdefault(e.service, e.timestamp)
        incidents.append(Incident(
            case_id=case_id, application=application,
            start_time=members[0].timestamp, end_time=members[-1].timestamp,
            affected_services=sorted(first_seen, key=first_seen.get),
            events=members, n_raw_alerts=sum(e.count for e in members),
            max_severity=max((e.severity for e in members), key=SEVERITY_ORDER.get)
            if trigger is None or any(e.detector in trigger for e in members) else "info",
        ))
    # attribute raw (pre-dedup) alert total proportionally is unnecessary: count already sums duplicates
    assert sum(i.n_raw_alerts for i in incidents) == n_raw
    return sorted(incidents, key=lambda i: i.start_time)


def primary_incident(incidents: list[Incident]) -> Incident | None:
    """The incident that best represents the case: the one with the largest
    total anomaly score mass (used when one case = one investigation)."""
    actionable = [i for i in incidents if i.max_severity != "info"]
    if not actionable:
        return None
    return max(actionable, key=lambda i: sum(e.score * e.count for e in i.events))


def compression_ratio(n_raw: int, incidents: list[Incident]) -> float:
    return n_raw / max(len(incidents), 1)
