"""Service dependency graphs (NetworkX DiGraph, edges = caller -> callee).

An application graph merges two sources, and every edge records which one:
  * observed   - parent/child span relationships seen in this dataset's traces
                 (dataset_pipeline/reports/dependency_graph_<app>.json)
  * configured - the application's documented architecture
                 (dataset_pipeline/config/topology/<app>.yaml)
Faults propagate AGAINST edge direction (a slow callee slows its callers).
"""
from __future__ import annotations

import json
from functools import lru_cache

import networkx as nx
import yaml

from aiops import config
from aiops.data import harmonize as H


def _add_edge(g: nx.DiGraph, u: str, v: str, origin: str, **attrs) -> None:
    if u == v:
        return
    if g.has_edge(u, v):
        prev = g[u][v]["origin"]
        g[u][v]["origin"] = prev if prev == origin else "both"
        for k, val in attrs.items():
            g[u][v][k] = val
    else:
        g.add_edge(u, v, origin=origin, **attrs)


@lru_cache(maxsize=None)
def app_graph(application: str) -> nx.DiGraph:
    g = nx.DiGraph(application=application)
    services = H.app_services(application)
    g.add_nodes_from(services)
    aliases = H.service_aliases(application)

    cfg_path = config.TOPOLOGY_CONFIG_DIR / f"{application}.yaml"
    cfg = yaml.safe_load(cfg_path.read_text()) if cfg_path.exists() else {}
    for u, v in cfg.get("edges", []) or []:
        _add_edge(g, u, v, "configured")
    if cfg.get("derive_db_edges"):
        sset = set(services)
        for s in services:
            if s.endswith("-service"):
                stem = s[: -len("-service")]
                for db in (f"{stem}-mongo", f"{stem}-mysql"):
                    if db in sset:
                        _add_edge(g, s, db, "configured")

    obs_path = config.PIPELINE_REPORTS / f"dependency_graph_{application}.json"
    if obs_path.exists():
        obs = json.loads(obs_path.read_text())
        for e in obs.get("edges", []):
            u = aliases.get(e["source_service"], e["source_service"])
            v = aliases.get(e["destination_service"], e["destination_service"])
            if u in g and v in g:
                _add_edge(g, u, v, "observed", requests=e.get("total_requests", 0),
                          error_rate=e.get("error_rate", 0.0))

    for n in g.nodes:
        g.nodes[n]["user_facing"] = n in set(cfg.get("user_facing", []) or [])
        g.nodes[n]["datastore"] = n in set(cfg.get("datastores", []) or []) or n.endswith(("-db", "-mongo", "-mysql")) or n == "redis"
    return g


def case_graph(application: str, edges_df=None, services: list[str] | None = None) -> nx.DiGraph:
    """Application graph + edges observed in this particular case's traces."""
    g = app_graph(application).copy()
    if services:
        g.add_nodes_from(s for s in services if s not in H.pseudo_nodes(application))
    if edges_df is not None and not edges_df.empty:
        agg = edges_df.groupby(["source_service", "destination_service"])["request_count"].sum()
        for (u, v), n in agg.items():
            if u in g and v in g:
                _add_edge(g, u, v, "observed", case_requests=int(n))
    return g


def hop_distance(g: nx.DiGraph, a: str, b: str, cutoff: int = 6) -> int | None:
    """Undirected hop distance (None if not connected within cutoff)."""
    if a == b:
        return 0
    if a not in g or b not in g:
        return None
    try:
        d = nx.shortest_path_length(g.to_undirected(as_view=True), a, b)
        return d if d <= cutoff else None
    except nx.NetworkXNoPath:
        return None


def callers_of(g: nx.DiGraph, service: str) -> set[str]:
    """Every service that (transitively) calls `service` - i.e. who a fault in
    `service` can propagate to."""
    return nx.ancestors(g, service) if service in g else set()


def to_json(g: nx.DiGraph) -> dict:
    return {
        "nodes": [{"id": n, **{k: v for k, v in d.items()}} for n, d in g.nodes(data=True)],
        "edges": [{"source": u, "target": v, **d} for u, v, d in g.edges(data=True)],
    }
