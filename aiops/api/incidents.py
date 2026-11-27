"""Incident management API (P15), mounted inside the protected /api router of
aiops/api/main.py. Every route needs a signed-in user; changes need the global
role `engineer` + CSRF (require_engineer) and, for a dataset-variant project's
incident, an owner/editor role in that project (views.incident_for).

Scope rule (enforced in SQL): incidents with project_id NULL belong to the
original project (all signed-in users); others only to members of their project.

  GET  /incidents                     list (filters, sort, paging; total in X-Total-Count)
  GET  /incidents/stats               summary cards for the same filters
  GET  /incidents/{id}                details (+ ?project_id= enforces the URL's project context)
  GET  /incidents/{id}/timeline       telemetry series for the chart (unchanged name, existing page)
  GET  /incidents/{id}/lifecycle      chronological timeline (telemetry clock + processing clock)
  GET  /incidents/{id}/anomalies      contributing anomalies + detector configuration
  GET  /incidents/{id}/rca            RCA with dependencies, alternatives, evidence gaps
  GET  /incidents/{id}/graph          dependency graph of the incident's own case
  GET  /incidents/{id}/investigations investigation history
  POST /incidents/{id}/investigate    (re-)run RCA + agent with project-scoped retrieval
  POST /incidents/{id}/status         lifecycle transition (validated)
  POST /incidents/{id}/comments       comment
  POST /incidents/{id}/owner          assign / unassign
  POST /incidents/{id}/recommendations   propose an allowlisted action (safety gate applies)
  POST /recommendations/{id}/decision     approve / reject (dry run only)
"""
from __future__ import annotations

import importlib
import logging
import math
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from aiops import config
from aiops.agent.actions import ACTIONS
from aiops.api.security import ID_PATTERN, current_user, require_engineer
from aiops.auth.service import CurrentUser
from aiops.db.audit import audit
from aiops.db.models import AuditRow, ProjectRow, RecommendationRow
from aiops.db.session import session_scope
from aiops.incidents import lifecycle as LC
from aiops.incidents import report as R
from aiops.incidents import service as isvc
from aiops.incidents import views as V

log = logging.getLogger("aiops.incidents")
router = APIRouter(tags=["incidents"])
Id = lambda: PathParam(pattern=ID_PATTERN)      # noqa: E731
ScopeId = lambda: Query(None, pattern=r"^(original|PRJ-[0-9a-f]{10})$")  # noqa: E731


def clean(x):
    """JSON-safe: NaN/inf -> None (stored observed values can be NaN)."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


def _lazy(module: str):
    try:
        return importlib.import_module(module)
    except ImportError as e:
        raise HTTPException(503, f"Analysis features are unavailable on this server ({e}).")


def _day(d: date | None, end: bool = False) -> float | None:
    if d is None:
        return None
    ts = datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()
    return ts + 86400 if end else ts


def _filters(project_id, family, variant, severity, status, service, date_from, date_to, q, case_id, open_only,
             sort, order, limit, offset, min_severity=None) -> dict:
    if status and status.upper() not in LC.STATUSES:
        raise HTTPException(422, f"status must be one of {', '.join(LC.STATUSES)}")
    return {"family": family, "variant": variant, "severity": severity, "status": status.upper() if status else None,
            "service": service, "date_from": _day(date_from), "date_to": _day(date_to, end=True), "q": q,
            "case_id": case_id, "open_only": open_only, "sort": sort, "order": order, "limit": limit, "offset": offset,
            "min_severity": min_severity}


FilterQ = dict(
    family=Query(None, pattern=r"^RE\d+$"), variant=Query(None, pattern=r"^RE\d+-[A-Z]{2,4}$"),
    severity=Query(None, pattern="^(critical|warning|info)$"), status=Query(None, max_length=32),
    service=Query(None, max_length=128), date_from=Query(None), date_to=Query(None),
    q=Query(None, max_length=200), case_id=Query(None, pattern=ID_PATTERN), open_only=Query(False),
    min_severity=Query(None, pattern="^warning$"),
)


# ------------------------------------------------------------------ list + stats
@router.get("/incidents")
def list_incidents(response: Response, project_id: str | None = ScopeId(), family: str | None = FilterQ["family"],
                   variant: str | None = FilterQ["variant"], severity: str | None = FilterQ["severity"],
                   status: str | None = FilterQ["status"], service: str | None = FilterQ["service"],
                   date_from: date | None = FilterQ["date_from"], date_to: date | None = FilterQ["date_to"],
                   q: str | None = FilterQ["q"], case_id: str | None = FilterQ["case_id"], open_only: bool = FilterQ["open_only"],
                   min_severity: str | None = FilterQ["min_severity"],
                   sort: str = Query("detected", pattern="^(detected|created|updated|severity|status)$"),
                   order: str = Query("desc", pattern="^(asc|desc)$"),
                   limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0),
                   user: CurrentUser = Depends(current_user)):
    """All incidents the user may see (every project); project_id=original|PRJ-… narrows to one project."""
    f = _filters(project_id, family, variant, severity, status, service, date_from, date_to, q, case_id, open_only,
                 sort, order, limit, offset, min_severity)
    with session_scope() as s:
        items, total = V.list_incidents(s, V.Scope(s, user, project_id), f)
    response.headers["X-Total-Count"] = str(total)
    return clean(items)


@router.get("/incidents/stats")
def incident_stats(project_id: str | None = ScopeId(), family: str | None = FilterQ["family"],
                   variant: str | None = FilterQ["variant"], severity: str | None = FilterQ["severity"],
                   status: str | None = FilterQ["status"], service: str | None = FilterQ["service"],
                   date_from: date | None = FilterQ["date_from"], date_to: date | None = FilterQ["date_to"],
                   q: str | None = FilterQ["q"], min_severity: str | None = FilterQ["min_severity"],
                   user: CurrentUser = Depends(current_user)):
    f = _filters(project_id, family, variant, severity, status, service, date_from, date_to, q, None, False,
                 "detected", "desc", 10 ** 9, 0, min_severity)
    with session_scope() as s:
        return V.stats(s, V.Scope(s, user, project_id), f)


# ------------------------------------------------------------------ one incident
@router.get("/incidents/{incident_id}")
def incident(incident_id: str = Id(), project_id: str | None = ScopeId(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id, project_id=project_id)
        projects = V.project_index(s)
        out = V.summary(r, projects, V._last_activity(s, [r.id]))
        out["events"] = [V.event_view(e) for e in sorted(r.events, key=lambda e: e.timestamp)]
        if r.rca:
            out["rca"] = {"method": r.rca.method, "status": r.rca.status, "anomaly_time": r.rca.anomaly_time,
                          "confidence": r.rca.confidence, "causal_path": r.rca.causal_path,
                          "affected_services": r.rca.affected_services, "evidence_limitations": r.rca.evidence_limitations,
                          "predicted_fault_type": r.rca.predicted_fault_type,
                          "fault_type_confidence": r.rca.fault_type_confidence,
                          "candidates": [{"rank": c.rank, "service": c.service, "score": c.score, "confidence": c.confidence,
                                          "reason_codes": c.reason_codes, "features": c.features} for c in r.rca.candidates],
                          "evidence": [{"evidence_id": e.evidence_id, "type": e.type, "service": e.service,
                                        "summary": e.summary, "timestamp": e.timestamp} for e in r.rca.evidence]}
        if r.investigation:
            i = r.investigation
            out["investigation"] = {"explanation": i.explanation, "llm_used": i.llm_used, "llm_model": i.llm_model,
                                    "grounding": i.grounding, "retrieved": i.retrieved, "steps_taken": i.steps_taken,
                                    "created_at": i.created_at}
        out["recommendations"] = [V.recommendation_view(x) for x in r.recommendations]
        out["audit"] = [{"ts": a.ts, "actor": a.actor, "action": a.action, "detail": a.detail}
                        for a in s.scalars(select(AuditRow).where(AuditRow.incident_id == incident_id).order_by(AuditRow.ts))]
        out["description"] = V.problem_description(r)
        out["resolution_note"], out["resolved_at"] = r.resolution_note, r.resolved_at
        out["allowed_transitions"] = [{"status": t, "label": LC.LABEL[t], "note_required": t in LC.NOTE_REQUIRED}
                                      for t in LC.manual_targets(r.status)]
        out["can_investigate"] = LC.canonical(r.status) in LC.INVESTIGABLE
        out["available_actions"] = [{"action_id": a.action_id, "risk": a.risk, "description": a.description,
                                     "read_only": a.read_only} for a in ACTIONS.values()]
        out["services"] = V.case_meta(r.case_id).get("services") or r.affected_services
        return clean(out)


@router.get("/incidents/{incident_id}/lifecycle")
def lifecycle(incident_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        return clean(V.lifecycle_timeline(s, V.incident_for(s, user, incident_id)))


@router.get("/incidents/{incident_id}/anomalies")
def anomalies(incident_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id)
        return clean({"items": [V.event_view(e) for e in sorted(r.events, key=lambda e: e.timestamp)],
                      "detection": V.detection_config(r)})


@router.get("/incidents/{incident_id}/rca")
def rca(incident_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        return clean(V.rca_view(V.incident_for(s, user, incident_id)))


@router.get("/incidents/{incident_id}/investigations")
def investigations(incident_id: str = Id(), user: CurrentUser = Depends(current_user)):
    kinds = ("investigation_started", "investigation_superseded", "investigation_failed", "rca_completed",
             "recommendation_proposed")
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id)
        rows = s.scalars(select(AuditRow).where(AuditRow.incident_id == r.id, AuditRow.action.in_(kinds)).order_by(AuditRow.ts))
        current = None
        if r.investigation:
            current = {"explanation": r.investigation.explanation, "steps": r.investigation.steps_taken,
                       "retrieved": r.investigation.retrieved, "created_at": r.investigation.created_at,
                       "llm_used": r.investigation.llm_used, "grounding": r.investigation.grounding}
        return clean({"current": current, "history": [{"ts": a.ts, "actor": a.actor, "action": a.action, "detail": a.detail}
                                                       for a in rows]})


@router.get("/incidents/{incident_id}/timeline")
def timeline(incident_id: str = Id(), metrics: str = Query("cpu,mem,latency_p90,error,throughput", max_length=200),
             max_services: int = Query(6, ge=1, le=20), user: CurrentUser = Depends(current_user)):
    """Telemetry series of the incident's own case for the chart."""
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id)
        services = ([c.service for c in r.rca.candidates[:3]] if r.rca else []) + list(r.affected_services)
        services = list(dict.fromkeys(services))[:max_services]
        events = [{"timestamp": e.timestamp, "service": e.service, "detector": e.detector,
                   "metric_name": e.metric_name, "severity": e.severity} for e in r.events]
        case_id, onset, start = r.case_id, r.estimated_onset, r.start_time
    case = _lazy("aiops.data.loader").load_case(case_id)
    m = case.metrics
    series = []
    for svc in services:
        sm = m[m["service"] == svc]
        for met in metrics.split(","):
            if met in sm.columns and sm[met].notna().any():
                series.append({"service": svc, "metric": met, "points": sm[["timestamp", met]].dropna().values.tolist()})
    return clean({"services": services, "series": series, "events": events, "incident_start": start,
                  "estimated_onset": onset, "case_start": float(case.start), "warmup_end": float(case.start + config.WARMUP_SEC)})


@router.get("/incidents/{incident_id}/graph")
def graph(incident_id: str = Id(), user: CurrentUser = Depends(current_user)):
    """Dependency graph of the incident's own case: documented topology + edges observed in that case."""
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id)
        ranks = {c.service: (c.rank, c.confidence) for c in r.rca.candidates} if r.rca else {}
        path = r.rca.causal_path if r.rca else []
        affected = set(r.affected_services) | (set(r.rca.affected_services) if r.rca else set())
        case_id = r.case_id
    case = _lazy("aiops.data.loader").load_case(case_id)
    tg = _lazy("aiops.topology.graph")
    g = tg.to_json(tg.case_graph(case.application, case.edges, case.services))
    for n in g["nodes"]:
        rk = ranks.get(n["id"])
        n["rank"], n["confidence"] = (rk if rk else (None, None))
        n["affected"] = n["id"] in affected
        n["on_path"] = n["id"] in path
    for e in g["edges"]:
        e["on_path"] = any(path[i] == e["source"] and path[i + 1] == e["target"] for i in range(len(path) - 1))
    return clean(g)


# ------------------------------------------------------------------ changes
class StatusIn(BaseModel):
    status: str = Field(max_length=32)
    note: str = Field("", max_length=4000)


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class OwnerIn(BaseModel):
    email: str | None = Field(None, max_length=254)


class ProposalIn(BaseModel):
    action_id: str = Field(max_length=64)
    target: str = Field(max_length=128)
    rationale: str = Field("", max_length=2000)


@router.post("/incidents/{incident_id}/status")
def change_status(body: StatusIn, incident_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id, need="edit")
        frm = isvc.set_status(s, user, r, body.status, body.note)
        return {"incident_id": r.id, "from": frm, "status": LC.canonical(r.status),
                "allowed_transitions": LC.manual_targets(r.status)}


@router.post("/incidents/{incident_id}/comments", status_code=201)
def comment(body: CommentIn, incident_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        isvc.add_comment(s, user, V.incident_for(s, user, incident_id, need="edit"), body.text)
    return {"incident_id": incident_id}


@router.post("/incidents/{incident_id}/owner")
def owner(body: OwnerIn, incident_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id, need="edit")
        isvc.set_owner(s, user, r, body.email)
        return {"incident_id": r.id, "owner": r.owner}


@router.post("/incidents/{incident_id}/recommendations", status_code=201)
def propose(body: ProposalIn, incident_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        r = V.incident_for(s, user, incident_id, need="edit")
        return V.recommendation_view(isvc.propose(s, user, r, body.action_id, body.target, body.rationale))


@router.post("/incidents/{incident_id}/investigate")
def investigate(incident_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    try:
        with session_scope() as s:
            return isvc.investigate(s, user, V.incident_for(s, user, incident_id, need="edit"))
    except isvc.InvestigationFailed as e:     # the transaction was rolled back: the previous result is intact
        log.exception("investigation failed for %s", incident_id)
        with session_scope() as s:
            audit(s, incident_id, user.email, "investigation_failed", error=str(e)[:500])
        raise HTTPException(502, "The investigation failed; the previous result was kept. The error was recorded "
                                 "in the incident's activity log.")


class DecisionIn(BaseModel):
    # the reviewer is the signed-in user; a "reviewer" field in the body is ignored
    decision: str = Field(max_length=16)
    comment: str = Field("", max_length=2000)


@router.post("/recommendations/{recommendation_id}/decision")
def decision(body: DecisionIn, recommendation_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    if body.decision not in ("approve", "reject"):
        raise HTTPException(422, "decision must be 'approve' or 'reject'")
    with session_scope() as s:
        rec = s.get(RecommendationRow, recommendation_id)
        if rec is not None:
            V.incident_for(s, user, rec.incident_id, need="edit")
    try:
        return _lazy("aiops.service.pipeline").decide(recommendation_id, body.decision, user.email, body.comment.strip())
    except KeyError:
        raise HTTPException(404, recommendation_id)
    except ValueError as e:
        raise HTTPException(409, str(e))


# ------------------------------------------------------------------ project-level views
@router.get("/projects/{project_id}/incident-views/{view}")
def project_view(project_id: str = Id(), view: str = PathParam(pattern="^(anomalies|rca|investigations)$"),
                 user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        scope = V.Scope(s, user, project_id)
        if view == "anomalies":
            return clean(V.project_anomalies(s, scope))
        if view == "rca":
            return clean(V.project_rca(s, scope))
        return clean(V.project_investigations(s, scope))


@router.get("/projects/{project_id}/report")
def project_report(project_id: str = Id(), format: str = Query("md", pattern="^(md|csv)$"),
                   user: CurrentUser = Depends(current_user)):
    """Incident report (Markdown) or incident export (CSV) of one project, from its own records only."""
    with session_scope() as s:
        scope = V.Scope(s, user, project_id)
        p = scope.project or s.scalar(select(ProjectRow).where(ProjectRow.id == project_id))
        name = (p.name if p else "project").replace('"', "")
        body = R.markdown(s, scope, p) if format == "md" else R.csv_text(s, scope)
    fname = f"{name} incidents.{'md' if format == 'md' else 'csv'}"
    ascii_name = fname.encode("ascii", "replace").decode().replace("?", "_")
    return Response(body, media_type="text/markdown; charset=utf-8" if format == "md" else "text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{ascii_name}"'})

