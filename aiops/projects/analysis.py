"""P14 project-scoped analysis for dataset-variant projects (RE1-OB, RE2-TT, ...).

Isolation rules enforced here (and tested in tests/test_variant_projects.py):
  * a project only lists and replays cases whose source_dataset == its variant;
  * incidents it creates carry its project id (IncidentRow.project_id) and are only
    listed for that project; the original project's incidents keep project_id NULL;
  * retrieval of past incidents is limited to the same variant (KnowledgeBase sources);
  * the dependency view uses the application's documented topology plus edges observed
    in this variant's traces only.
Shared on purpose (documented limitation): the trained detectors/RCA models and the
general runbooks/application notes; they were trained or written once, from the train
split, and are not dataset records of any one variant.
"""
from __future__ import annotations

import csv
import importlib
import json
import threading
import time
from collections import defaultdict

from sqlalchemy import func, select

from aiops import config
from aiops.auth.service import CurrentUser
from aiops.db.audit import audit
from aiops.db.models import AuditRow, IncidentRow
from aiops.db.session import session_scope
from aiops.projects.service import ProjectError, access, touch

_running: set[tuple[str, str]] = set()
_lock = threading.Lock()


def _lazy(module: str):
    """The analysis stack (pandas, scikit-learn, PyTorch) is loaded on first use."""
    try:
        return importlib.import_module(module)
    except ImportError as e:
        raise ProjectError(503, f"Analysis features are unavailable on this server ({e}).")


def require_variant(p) -> str:
    if p.kind != "dataset_variant" or not p.dataset_variant:
        raise ProjectError(409, "Only dataset-variant projects have their own cases. The original project's analysis "
                                "is on the Incidents, Live monitoring and Evaluation pages.")
    return p.dataset_variant


def case_meta(case_id: str) -> dict | None:
    path = config.CASE_STORE / case_id / "meta.json"
    if "/" in case_id or "\\" in case_id or ".." in case_id or not path.exists():
        return None
    return json.loads(path.read_text())


def variant_case_ids(variant: str) -> list[str]:
    return sorted(d.name for d in config.CASE_STORE.glob(f"{variant}__*") if (d / "meta.json").exists())


def project_cases(s, p) -> dict:
    variant = require_variant(p)
    split = _lazy("aiops.data.labels").split_of()
    per_case = dict(s.execute(select(IncidentRow.case_id, func.count()).where(IncidentRow.project_id == p.id)
                              .group_by(IncidentRow.case_id)).all())
    cases = []
    for cid in variant_case_ids(variant):
        m = case_meta(cid) or {}
        if m.get("source_dataset") != variant:       # defensive: never list another variant's case
            continue
        cases.append({"case_id": cid, "split": split.get(cid), "has_logs": bool(m.get("has_logs")),
                      "has_traces": bool(m.get("has_traces")), "incidents": per_case.get(cid, 0),
                      "running": (p.id, cid) in _running})
    n_inc = s.scalar(select(func.count()).select_from(IncidentRow).where(IncidentRow.project_id == p.id)) or 0
    return {"variant": variant, "cases": cases,
            "summary": {"cases": len(cases), "analysed_cases": sum(c["incidents"] > 0 for c in cases),
                        "incidents": n_inc, "running": sum(c["running"] for c in cases)}}


def replay_case(user: CurrentUser, project_id: str, case_id: str) -> dict:
    """Runs detection -> correlation -> RCA -> agent on one case of this project's variant;
    the incidents belong to this project only."""
    with session_scope() as s:
        p, _ = access(s, user, project_id, "edit")
        variant = require_variant(p)
    m = case_meta(case_id)
    if m is None or m.get("source_dataset") != variant:
        raise ProjectError(404, f"Case {case_id} is not part of dataset variant {variant}.")
    key = (project_id, case_id)
    with _lock:
        if key in _running:
            raise ProjectError(409, f"Case {case_id} is already being analysed in this project.")
        _running.add(key)
    try:
        t0 = time.time()
        ids = _lazy("aiops.service.pipeline").process_case(case_id, actor=user.email, project_id=project_id,
                                                           knowledge_sources=[variant])
        seconds = round(time.time() - t0, 1)
    finally:
        with _lock:
            _running.discard(key)
    discarded = False
    with session_scope() as s:
        p, _ = access(s, user, project_id, "read", trash=True)
        if p.deleted_at is not None:              # deleted while the case was being processed:
            for row in s.scalars(select(IncidentRow).where(IncidentRow.id.in_(ids))):
                s.delete(row)                     # drop the orphaned results (committed before raising)
            discarded = True
    if discarded:
        raise ProjectError(409, "The project was moved to the trash while the case was analysed; "
                                "its new incidents were discarded.")
    with session_scope() as s:
        p, _ = access(s, user, project_id, "read")
        n_cases = len(variant_case_ids(variant))
        done = s.scalar(select(func.count(func.distinct(IncidentRow.case_id))).where(IncidentRow.project_id == p.id)) or 0
        p.processing_status = "analysed" if done >= n_cases else "partially_analysed"
        touch(p)
        audit(s, None, user.email, "project_case_analysed", project_id=p.id, case_id=case_id, incidents=ids,
              seconds=seconds)
    return {"case_id": case_id, "incident_ids": ids, "seconds": seconds}


def topology(s, p) -> dict:
    """Documented application topology + edges observed in THIS variant's traces only."""
    variant = require_variant(p)
    G = _lazy("aiops.topology.graph")
    H = _lazy("aiops.data.harmonize")
    nx = _lazy("networkx")
    base = G.app_graph(p.application)
    g = nx.DiGraph()
    g.add_nodes_from(base.nodes(data=True))
    for u, v, d in base.edges(data=True):
        if d.get("origin") == "configured":
            g.add_edge(u, v, origin="configured")
    aliases = H.service_aliases(p.application)
    agg: dict[tuple[str, str], int] = defaultdict(int)
    path = config.PROCESSED_DIR / variant / "dependency_edges.csv"
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("source_dataset") != variant:
                    continue
                u, v = aliases.get(r["source_service"], r["source_service"]), aliases.get(r["destination_service"], r["destination_service"])
                if u != v and u in g and v in g:
                    agg[(u, v)] += int(float(r.get("request_count") or 0))
    for (u, v), n in agg.items():
        if g.has_edge(u, v):
            g.edges[u, v].update(origin="configured+observed", requests=n)
        else:
            g.add_edge(u, v, origin="observed", requests=n)
    nodes = [{"id": n, "rank": None, "confidence": None, "affected": False, "on_path": False,
              "datastore": bool(d.get("datastore")), "user_facing": bool(d.get("user_facing"))} for n, d in g.nodes(data=True)]
    edges = [{"source": u, "target": v, "origin": d.get("origin", "configured"), "on_path": False,
              "requests": d.get("requests", 0)} for u, v, d in g.edges(data=True)]
    return {"variant": variant, "application": p.application, "nodes": nodes, "edges": edges,
            "observed_edges": len(agg), "has_traces": "traces" in (p.modalities or [])}


APPLICATIONS = ("online-boutique", "sock-shop", "train-ticket")


def original_topology(application: str) -> dict:
    """Original project (all variants): documented topology + edges observed in any variant's traces
    of that application (the pipeline's dependency_graph_<app>.json)."""
    if application not in APPLICATIONS:
        raise ProjectError(422, f"application must be one of {', '.join(APPLICATIONS)}.")
    G = _lazy("aiops.topology.graph")
    g = G.app_graph(application)
    nodes = [{"id": n, "rank": None, "confidence": None, "affected": False, "on_path": False,
              "datastore": bool(d.get("datastore")), "user_facing": bool(d.get("user_facing"))} for n, d in g.nodes(data=True)]
    # app_graph marks an edge that is both documented and seen in traces as "both"; use the same
    # label as the variant graphs ("configured+observed") and count it as observed (F9)
    edges = [{"source": u, "target": v, "on_path": False, "requests": d.get("requests", 0),
              "origin": "configured+observed" if d.get("origin") == "both" else d.get("origin", "configured")}
             for u, v, d in g.edges(data=True)]
    observed = sum(1 for e in edges if "observed" in e["origin"])
    return {"variant": None, "application": application, "applications": list(APPLICATIONS), "nodes": nodes,
            "edges": edges, "observed_edges": observed, "has_traces": observed > 0}


def knowledge_search(p, query: str, k: int = 5) -> list[dict]:
    kb = _lazy("aiops.knowledge.index").kb()
    sources = [p.dataset_variant] if p.kind == "dataset_variant" else None
    docs = kb.search(query, k=k, application=p.application if p.kind == "dataset_variant" else None,
                     sources=sources, mmr_lambda=None)
    return [{"doc_id": d.doc_id, "kind": d.kind, "title": d.title, "score": d.score, "text": d.text[:600],
             "source_case": d.metadata.get("source_case")} for d in docs]


def history(s, p, limit: int = 200) -> list[dict]:
    rows = s.scalars(select(AuditRow).where(AuditRow.detail["project_id"].as_string() == p.id)
                     .order_by(AuditRow.ts.desc()).limit(limit))
    return [{"ts": r.ts, "actor": r.actor, "action": r.action, "detail": r.detail} for r in rows]
