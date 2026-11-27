"""P15 read side of incident management: project scope, list/summary, problem
description, lifecycle timeline, RCA view and project-level aggregations.

Scope: an incident with project_id NULL belongs to the original AI Incident
Response project (visible to every signed-in user, as before P15); any other
incident belongs to its dataset-variant project and is visible to that
project's members only. Every query here is filtered by that rule in SQL.
No pandas: these views keep working when the analysis libraries cannot load.
"""
from __future__ import annotations

import importlib
import json
import time

from sqlalchemy import func, or_, select

from aiops import config
from aiops.agent.actions import ACTIONS
from aiops.auth.service import CurrentUser
from aiops.db.models import (AnomalyEventRow, AuditRow, IncidentRow, ProjectMemberRow, ProjectRow, RCAResultRow,
                             RecommendationRow)
from aiops.incidents import lifecycle as LC
from aiops.projects.service import ProjectError, access

SEVERITY_RANK = {"critical": 2, "warning": 1, "info": 0}
FAULT_LABEL = {"CPU_SATURATION": "CPU saturation", "MEMORY_LEAK": "Memory leak", "DISK_IO_STRESS": "Disk I/O stress",
               "NETWORK_DELAY": "Network delay", "PACKET_LOSS": "Packet loss", "SOCKET_EXHAUSTION": "Socket exhaustion"}
RCA_STATUS_TEXT = {"completed": "identified", "ambiguous": "ambiguous", "insufficient_evidence": "inconclusive",
                   "failed": "failed"}


# ------------------------------------------------------------------ scope
class Scope:
    """Which incidents a request may see. project=None means: everything this user may see."""

    def __init__(self, s, user: CurrentUser, project_id: str | None = None):
        self.user = user
        self.member_ids = [pid for (pid,) in s.execute(
            select(ProjectMemberRow.project_id).join(ProjectRow, ProjectRow.id == ProjectMemberRow.project_id)
            .where(ProjectMemberRow.user_id == user.id, ProjectRow.deleted_at.is_(None)))]
        self.project = None
        self.original_only = False
        if project_id == "original":
            self.original_only = True
        elif project_id:
            p, _ = access(s, user, project_id)              # 404 for non-members
            if p.kind == "original":
                self.original_only = True
            elif p.kind == "dataset_variant":
                self.project = p
            else:
                raise ProjectError(409, "This project has no incident pipeline (it is not the original project or a dataset variant).")

    def condition(self):
        if self.original_only:
            return IncidentRow.project_id.is_(None)
        if self.project is not None:
            return IncidentRow.project_id == self.project.id
        return or_(IncidentRow.project_id.is_(None), IncidentRow.project_id.in_(self.member_ids or ["-"]))


def project_index(s) -> dict:
    """project id -> display info; None -> the original project."""
    orig = s.scalar(select(ProjectRow).where(ProjectRow.kind == "original"))
    out = {None: {"project_id": orig.id if orig else None, "project_name": orig.name if orig else "AI Incident Response Engineer",
                  "project_kind": "original", "dataset_family": None, "dataset_variant": None}}
    for p in s.scalars(select(ProjectRow).where(ProjectRow.kind == "dataset_variant")):
        out[p.id] = {"project_id": p.id, "project_name": p.name, "project_kind": "dataset_variant",
                     "dataset_family": p.dataset_family, "dataset_variant": p.dataset_variant}
    return out


# ------------------------------------------------------------------ titles and summaries
def fault_label(f: str | None) -> str | None:
    return FAULT_LABEL.get(f, f.replace("_", " ").lower()) if f else None


def title(r: IncidentRow) -> str:
    rca = r.rca
    top = rca.candidates[0].service if rca and rca.candidates else None
    if rca and top and rca.status == "completed":
        f = fault_label(rca.predicted_fault_type)
        return f"{f} in {top}" if f else f"Fault in {top} (type unknown)"
    where = ", ".join(r.affected_services[:2]) + (f" +{len(r.affected_services) - 2}" if len(r.affected_services) > 2 else "")
    if rca:
        return f"Inconclusive: anomalies in {where or 'several services'}"
    return f"{'Low-severity anomalies' if r.severity == 'info' else 'Anomalies'} in {where or 'several services'}"


def root_cause_status(r: IncidentRow) -> str:
    if r.rca is None:
        return "not investigated"
    return RCA_STATUS_TEXT.get(r.rca.status, r.rca.status)


def _last_activity(s, ids: list[str]) -> dict[str, float]:
    if not ids:
        return {}
    return dict(s.execute(select(AuditRow.incident_id, func.max(AuditRow.ts)).where(AuditRow.incident_id.in_(ids))
                          .group_by(AuditRow.incident_id)).all())


def summary(r: IncidentRow, projects: dict, last: dict[str, float] | None = None) -> dict:
    top = r.rca.candidates[0] if r.rca and r.rca.candidates else None
    rec = r.recommendations[-1] if r.recommendations else None
    status = LC.canonical(r.status)
    return {"id": r.id, "title": title(r), "case_id": r.case_id, "application": r.application,
            "source_dataset": r.source_dataset, **projects.get(r.project_id, projects[None]),
            "start_time": r.start_time, "end_time": r.end_time,
            "estimated_onset": r.estimated_onset, "severity": r.severity, "status": status,
            "status_label": LC.LABEL[status], "affected_services": r.affected_services, "n_raw_alerts": r.n_raw_alerts,
            "n_events": r.n_events, "created_at": r.created_at,
            "updated_at": max(x for x in (r.updated_at, (last or {}).get(r.id), r.created_at) if x),
            "owner": r.owner, "top_candidate": {"service": top.service, "confidence": top.confidence} if top else None,
            "rca_status": r.rca.status if r.rca else None, "root_cause_status": root_cause_status(r),
            "predicted_fault_type": r.rca.predicted_fault_type if r.rca else None,
            "fault_type_confidence": r.rca.fault_type_confidence if r.rca else None,
            "recommendation": {"id": rec.id, "action_id": rec.action_id, "status": rec.status} if rec else None}


# ------------------------------------------------------------------ list + stats
SORTS = {"detected": IncidentRow.start_time, "created": IncidentRow.created_at, "severity": IncidentRow.severity}


def _filtered(s, scope: Scope, f: dict):
    q = select(IncidentRow).where(scope.condition())
    if f.get("family") or f.get("variant"):
        sub = select(ProjectRow.id).where(ProjectRow.kind == "dataset_variant")
        if f.get("family"):
            sub = sub.where(ProjectRow.dataset_family == f["family"])
        if f.get("variant"):
            sub = sub.where(ProjectRow.dataset_variant == f["variant"])
        q = q.where(IncidentRow.project_id.in_(sub))
    if f.get("severity"):
        q = q.where(IncidentRow.severity == f["severity"])
    if f.get("min_severity") == "warning":
        q = q.where(IncidentRow.severity.in_(("warning", "critical")))
    if f.get("status"):
        q = q.where(IncidentRow.status.in_(LC.stored_values(f["status"])))
    if f.get("open_only"):
        q = q.where(IncidentRow.status.not_in([v for c in LC.CLOSED_STATES for v in LC.stored_values(c)]))
    if f.get("case_id"):
        q = q.where(IncidentRow.case_id == f["case_id"])
    if f.get("date_from") is not None:
        q = q.where(IncidentRow.start_time >= f["date_from"])
    if f.get("date_to") is not None:
        q = q.where(IncidentRow.start_time < f["date_to"])
    return q


def list_incidents(s, scope: Scope, f: dict) -> tuple[list[dict], int]:
    rows = list(s.scalars(_filtered(s, scope, f)))
    projects = project_index(s)
    last = _last_activity(s, [r.id for r in rows])
    items = [summary(r, projects, last) for r in rows]
    if f.get("service"):
        items = [i for i in items if f["service"] in i["affected_services"]
                 or (i["top_candidate"] or {}).get("service") == f["service"]]
    if f.get("q"):
        needle = f["q"].lower()
        items = [i for i in items if any(needle in str(x).lower() for x in
                 (i["id"], i["title"], i["case_id"], i["project_name"], i["status_label"], *i["affected_services"]))]
    key = f.get("sort") or "detected"
    keyf = {"detected": lambda i: i["start_time"], "created": lambda i: i["created_at"],
            "updated": lambda i: i["updated_at"], "severity": lambda i: (SEVERITY_RANK.get(i["severity"], 0), i["start_time"]),
            "status": lambda i: LC.STATUSES.index(i["status"])}.get(key, lambda i: i["start_time"])
    items.sort(key=keyf, reverse=f.get("order", "desc") == "desc")
    total = len(items)
    off, lim = f.get("offset", 0), f.get("limit", 50)
    return items[off: off + lim], total


def stats(s, scope: Scope, f: dict) -> dict:
    items, total = list_incidents(s, scope, {**f, "offset": 0, "limit": 10 ** 9})
    by_status = {st: 0 for st in LC.STATUSES}
    for i in items:
        by_status[i["status"]] += 1
    return {"total": total,
            "open": sum(1 for i in items if i["status"] not in LC.CLOSED_STATES),
            "critical": sum(1 for i in items if i["severity"] == "critical"),
            "warning": sum(1 for i in items if i["severity"] == "warning"),
            "info": sum(1 for i in items if i["severity"] == "info"),
            "investigating": by_status["INVESTIGATING"] + by_status["REOPENED"],
            "awaiting_approval": by_status["AWAITING_APPROVAL"],
            "resolved": by_status["RESOLVED"] + by_status["CLOSED"],
            "by_status": by_status,
            "services": sorted({x for i in items for x in i["affected_services"]})}


# ------------------------------------------------------------------ one incident
def incident_for(s, user: CurrentUser, incident_id: str, need: str = "read", project_id: str | None = None) -> IncidentRow:
    """The incident if this user may see it (and, for writes, change it); otherwise 'not found'.
    With project_id (the URL's project context) the incident must belong to that project."""
    r = s.get(IncidentRow, incident_id)
    if r is None:
        raise ProjectError(404, "Incident not found.")
    if r.project_id:
        try:
            access(s, user, r.project_id, need)
        except ProjectError as e:
            raise ProjectError(404, "Incident not found.") if e.status == 404 else e
    elif need != "read" and user.role != "engineer":
        raise ProjectError(403, f"Your role ({user.role}) can view incidents but cannot change them.")
    if project_id:
        orig = s.scalar(select(ProjectRow.id).where(ProjectRow.kind == "original"))
        expected = None if project_id in ("original", orig) else project_id
        if r.project_id != expected:
            raise ProjectError(404, "Incident not found in this project.")
    return r


def case_meta(case_id: str | None) -> dict:
    if not case_id or "/" in case_id or "\\" in case_id or ".." in case_id:
        return {}
    p = config.CASE_STORE / case_id / "meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _fmt(v) -> str:
    if v is None:
        return "?"
    v = float(v)
    return f"{v:.3g}" if abs(v) < 1000 else f"{v:,.0f}"


def problem_description(r: IncidentRow) -> dict:
    """Observed facts (straight from stored anomaly events) separated from inferences (RCA/agent)."""
    ev = sorted(r.events, key=lambda e: (-(e.score or 0), e.timestamp))
    first = min(r.events, key=lambda e: e.timestamp) if r.events else None
    meta = case_meta(r.case_id)
    modalities = [m for m, k in (("metrics", "has_metrics"), ("logs", "has_logs"), ("traces", "has_traces")) if meta.get(k)]
    observed = []
    if first is not None:
        observed.append({"text": f"The first anomaly was detected at {_iso(first.timestamp)} on {first.service} "
                                 f"({first.signal_type}, {first.metric_name or first.detector}).", "evidence": [first.id]})
    observed.append({"text": f"{r.n_raw_alerts} raw alerts were grouped into this incident ({r.n_events} after de-duplication), "
                             f"affecting {len(r.affected_services)} service(s): {', '.join(r.affected_services) or 'none named'}.",
                     "evidence": [e.id for e in r.events]})
    for e in ev[:4]:
        if e.signal_type == "log" and e.log_snippets:
            txt = f"{e.service}: log pattern \"{e.log_snippets[0][:160]}\" appeared abnormally often (score {e.score:.2f})."
        elif e.observed_value is not None and e.baseline_value is not None:
            txt = (f"{e.service}: {e.metric_name or e.signal_type} was {_fmt(e.observed_value)} against a warm-up baseline of "
                   f"{_fmt(e.baseline_value)} (detector {e.detector}, score {e.score:.2f}).")
        else:
            txt = f"{e.service}: {e.metric_name or e.signal_type} flagged by {e.detector} (score {e.score:.2f})."
        observed.append({"text": txt, "evidence": [e.id]})
    observed.append({"text": "Telemetry available for this case: " + (", ".join(modalities) or "unknown") +
                             (". Not available: " + ", ".join(m for m in ("metrics", "logs", "traces") if m not in modalities)
                              if modalities and len(modalities) < 3 else "."), "evidence": []})
    inferred = []
    rca = r.rca
    if rca is None:
        inferred.append({"text": "No root cause analysis was run (incidents with only low-severity anomalies are recorded, not investigated). "
                                 "An engineer can start an investigation.", "source": "pipeline rule"})
    else:
        top = rca.candidates[0] if rca.candidates else None
        if rca.status == "completed" and top:
            f = fault_label(rca.predicted_fault_type)
            inferred.append({"text": f"The most likely origin is {top.service}" + (f", probably {f.lower()}" if f else "") +
                                     f" (relative score {top.confidence:.0%} among {len(rca.candidates)} candidates; not a calibrated probability).",
                             "source": f"RCA ({rca.method})"})
        else:
            inferred.append({"text": f"Root cause analysis is {RCA_STATUS_TEXT.get(rca.status, rca.status)}: the evidence does not single out one service.",
                             "source": f"RCA ({rca.method})"})
        if len(rca.causal_path) > 1:
            inferred.append({"text": "Probable propagation path: " + " → ".join(rca.causal_path) + ".", "source": "RCA + dependency graph"})
    impact = [s for s in r.affected_services if s in ("frontend", "front-end", "ts-ui-dashboard")]
    if impact:
        inferred.append({"text": f"User-facing service(s) affected ({', '.join(impact)}), so users were likely impacted.",
                         "source": "topology (user-facing services)"})
    return {"observed": observed, "inferred": inferred, "modalities": modalities}


def _iso(t: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(t)) if t else "?"


def lifecycle_timeline(s, r: IncidentRow) -> dict:
    """Chronology from stored records only. Two clocks: telemetry time (when it happened in the
    recording) and processing time (when this system and people acted)."""
    meta = case_meta(r.case_id)
    tel = []
    if meta.get("start") is not None:
        tel.append({"ts": meta["start"], "kind": "baseline",
                    "text": f"Recording starts; the first {config.WARMUP_SEC // 60} minutes are the normal baseline (warm-up).",
                    "until": meta["start"] + config.WARMUP_SEC})
    events = sorted(r.events, key=lambda e: e.timestamp)
    if events:
        e0 = events[0]
        tel.append({"ts": e0.timestamp, "kind": "first_anomaly",
                    "text": f"First anomaly: {e0.service} {e0.metric_name or e0.signal_type} ({e0.detector}, {e0.severity})."})
        for e in events[1:]:
            tel.append({"ts": e.timestamp, "kind": "anomaly",
                        "text": f"{e.service} {e.metric_name or e.signal_type} ({e.detector}, {e.severity}, score {e.score:.2f})."})
    tel.append({"ts": r.estimated_onset, "kind": "estimated_onset", "text": "Estimated fault onset (inferred from detector lags)."})
    tel.sort(key=lambda x: x["ts"])
    proc = [{"ts": a.ts, "kind": a.action, "actor": a.actor, "detail": a.detail} for a in
            s.scalars(select(AuditRow).where(AuditRow.incident_id == r.id).order_by(AuditRow.ts))]
    return {"telemetry": tel, "processing": proc, "status": LC.canonical(r.status),
            "resolved": LC.canonical(r.status) in ("RESOLVED", "CLOSED"), "resolution_note": r.resolution_note}


def _graph_neighbours(application: str, service: str | None) -> dict:
    if not service:
        return {"upstream": [], "downstream": []}
    try:
        g = importlib.import_module("aiops.topology.graph").app_graph(application)
    except ImportError:
        return {"upstream": [], "downstream": [], "note": "dependency graph unavailable on this server"}
    if service not in g:
        return {"upstream": [], "downstream": []}
    return {"upstream": sorted(g.predecessors(service)), "downstream": sorted(g.successors(service))}


def rca_view(r: IncidentRow) -> dict:
    rca = r.rca
    meta = case_meta(r.case_id)
    missing = [m for m, k in (("metrics", "has_metrics"), ("logs", "has_logs"), ("traces", "has_traces")) if meta and not meta.get(k)]
    if rca is None:
        return {"status": "not_investigated", "conclusive": False,
                "message": "No root cause analysis has been run for this incident.", "missing_modalities": missing}
    top = rca.candidates[0] if rca.candidates else None
    conclusive = rca.status == "completed" and top is not None
    ev_by_type: dict[str, list] = {"metric": [], "log": [], "trace": [], "topology": []}
    for e in rca.evidence:
        ev_by_type.setdefault(e.type, []).append({"evidence_id": e.evidence_id, "service": e.service, "summary": e.summary,
                                                  "timestamp": e.timestamp, "value": e.value, "baseline": e.baseline})
    gaps = list(rca.evidence_limitations) + [f"no {m} in this dataset" for m in missing]
    if top and len(rca.candidates) > 1 and rca.candidates[1].confidence >= 0.5 * top.confidence:
        gaps.append(f"the second candidate ({rca.candidates[1].service}) scores close to the first")
    return {"status": rca.status, "conclusive": conclusive,
            "message": None if conclusive else "RCA is inconclusive: treat the candidates below as hypotheses, not a finding.",
            "method": rca.method, "probable_root_cause": top.service if conclusive else None,
            "score_note": "Scores are softmax-normalised relative scores among the candidates, not calibrated probabilities.",
            "top": {"service": top.service, "score": top.confidence, "reason_codes": top.reason_codes} if top else None,
            "alternatives": [{"rank": c.rank, "service": c.service, "score": c.confidence, "reason_codes": c.reason_codes}
                             for c in rca.candidates[1:5]],
            "fault_type": rca.predicted_fault_type, "fault_type_label": fault_label(rca.predicted_fault_type),
            "fault_type_score": rca.fault_type_confidence, "causal_path": rca.causal_path,
            "dependencies": _graph_neighbours(r.application, top.service if top else None),
            "evidence": ev_by_type, "evidence_gaps": gaps, "missing_modalities": missing,
            "affected_services": rca.affected_services}


def recommendation_view(rec: RecommendationRow) -> dict:
    a = ACTIONS.get(rec.action_id)
    return {"id": rec.id, "action_id": rec.action_id, "target": rec.target, "risk_level": rec.risk_level,
            "approval_required": rec.approval_required, "steps": rec.steps, "runbook_ref": rec.runbook_ref,
            "rationale": rec.rationale, "status": rec.status,
            "expected_impact": a.description if a else None, "read_only": bool(a and a.read_only),
            "execution": ("dry run recorded; nothing was executed on infrastructure" if rec.status == "dry_run_executed"
                          else "not executed (rejected)" if rec.status == "rejected"
                          else "superseded by a newer investigation" if rec.status == "superseded"
                          else "waiting for a human decision" if rec.status in ("awaiting_approval", "proposed") else rec.status),
            "approvals": [{"decision": x.decision, "reviewer": x.reviewer, "comment": x.comment, "decided_at": x.decided_at}
                          for x in rec.approvals]}


def detection_config(r: IncidentRow) -> dict:
    p = config.MODELS_DIR / "detection_params.json"
    params = json.loads(p.read_text()) if p.exists() else {}
    used = sorted({e.detector for e in r.events})
    out = {}
    for d in used:
        v = params.get(d)
        if isinstance(v, dict) and r.application in v:
            v = v[r.application]
        out[d] = v
    return {"detectors": out, "trigger_detectors": params.get("ensemble", {}).get("trigger_detectors"),
            "severity_rules": "critical: score ≥ 0.9, or ≥ 0.75 on a user-facing service or an error signal; "
                              "warning: score ≥ 0.6; info: otherwise (aiops/detection/severity.py)"}


def event_view(e: AnomalyEventRow) -> dict:
    return {"id": e.id, "timestamp": e.timestamp, "service": e.service, "signal_type": e.signal_type,
            "detector": e.detector, "metric_name": e.metric_name, "observed_value": e.observed_value,
            "baseline_value": e.baseline_value, "deviation": e.deviation, "score": e.score, "severity": e.severity,
            "count": e.count, "log_snippets": e.log_snippets}


# ------------------------------------------------------------------ project-level aggregations
def project_anomalies(s, scope: Scope, limit: int = 500) -> dict:
    q = (select(AnomalyEventRow, IncidentRow.id, IncidentRow.case_id).join(IncidentRow, IncidentRow.id == AnomalyEventRow.incident_id)
         .where(scope.condition()).order_by(AnomalyEventRow.score.desc()))
    rows = s.execute(q).all()
    by_det, by_mod, by_sev = {}, {}, {}
    for e, _, _ in rows:
        by_det[e.detector] = by_det.get(e.detector, 0) + 1
        by_mod[e.signal_type] = by_mod.get(e.signal_type, 0) + 1
        by_sev[e.severity] = by_sev.get(e.severity, 0) + 1
    return {"total": len(rows), "by_detector": by_det, "by_modality": by_mod, "by_severity": by_sev,
            "items": [{**event_view(e), "incident_id": iid, "case_id": cid} for e, iid, cid in rows[:limit]]}


def project_rca(s, scope: Scope) -> dict:
    rows = list(s.scalars(select(IncidentRow).where(scope.condition(), IncidentRow.id.in_(select(RCAResultRow.incident_id)))
                          .order_by(IncidentRow.start_time.desc())))
    projects = project_index(s)
    items, counts, services = [], {}, {}
    for r in rows:
        v = rca_view(r)
        counts[r.rca.status] = counts.get(r.rca.status, 0) + 1
        if v.get("probable_root_cause"):
            services[v["probable_root_cause"]] = services.get(v["probable_root_cause"], 0) + 1
        items.append({"incident": summary(r, projects), "status": r.rca.status, "conclusive": v["conclusive"],
                      "top": v.get("top"), "fault_type_label": v.get("fault_type_label"), "evidence_gaps": v["evidence_gaps"]})
    return {"total": len(rows), "by_status": counts, "root_cause_services": services, "items": items}


def project_investigations(s, scope: Scope) -> list[dict]:
    rows = list(s.scalars(select(IncidentRow).where(scope.condition(), IncidentRow.investigation.has())
                          .order_by(IncidentRow.start_time.desc())))
    projects = project_index(s)
    out = []
    for r in rows:
        inv, rec = r.investigation, (r.recommendations[-1] if r.recommendations else None)
        out.append({"incident": summary(r, projects), "explanation": inv.explanation[:400], "llm_used": inv.llm_used,
                    "llm_model": inv.llm_model, "grounded": bool((inv.grounding or {}).get("grounded")),
                    "retrieved": [d.get("doc_id") for d in inv.retrieved], "created_at": inv.created_at,
                    "recommendation": recommendation_view(rec) if rec else None})
    return out


def scope_has_any(s, scope: Scope) -> bool:
    return (s.scalar(select(func.count()).select_from(IncidentRow).where(scope.condition())) or 0) > 0

