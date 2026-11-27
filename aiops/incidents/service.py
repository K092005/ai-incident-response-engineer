"""P15 write side of incident management: status changes, comments, owner,
engineer-proposed recommendations and (re-)investigation.

Every function receives an incident that the caller already loaded through
views.incident_for(..., need="edit"), i.e. project membership, role and CSRF
are checked before anything here runs. Each change is audit-logged.
"""
from __future__ import annotations

import importlib
import time

from sqlalchemy import select

from aiops.agent.actions import ACTIONS, SafetyViolation, check
from aiops.auth.service import CurrentUser, get_user
from aiops.contracts import AnomalyEvent, Incident, Recommendation
from aiops.db.audit import audit
from aiops.db.models import IncidentRow, ProjectMemberRow, ProjectRow, RecommendationRow
from aiops.incidents import lifecycle as LC
from aiops.incidents.views import case_meta
from aiops.projects.service import ProjectError


def set_status(s, user: CurrentUser, r: IncidentRow, status: str, note: str | None) -> str:
    try:
        frm = LC.change(s, r, status, user.email, note)          # returns the previous status
    except LC.TransitionError as e:
        raise ProjectError(409, str(e))
    new = LC.canonical(r.status)
    if new in LC.CLOSED_STATES:
        # F8: a resolved / false-positive / closed incident must not keep an open approval request
        pending = [x for x in r.recommendations if x.status in ("proposed", "awaiting_approval")]
        for x in pending:
            x.status = "withdrawn"
        if pending:
            audit(s, r.id, user.email, "recommendation_withdrawn", ids=[x.id for x in pending], reason=f"incident {new.lower()}")
    return frm


def add_comment(s, user: CurrentUser, r: IncidentRow, text: str) -> None:
    text = (text or "").strip()
    if not text:
        raise ProjectError(422, "The comment is empty.")
    r.updated_at = time.time()
    audit(s, r.id, user.email, "comment", text=text)


def set_owner(s, user: CurrentUser, r: IncidentRow, email: str | None) -> None:
    if email:
        u = get_user(s, email)
        if u is None or not u.is_active:
            raise ProjectError(404, "No active account with that e-mail address.")
        if r.project_id and not s.scalar(select(ProjectMemberRow).where(ProjectMemberRow.project_id == r.project_id,
                                                                         ProjectMemberRow.user_id == u.id)):
            raise ProjectError(422, "The owner must be a member of this incident's project.")
        email = u.email
    old, r.owner, r.updated_at = r.owner, email or None, time.time()
    audit(s, r.id, user.email, "owner_changed", **{"from": old, "to": email or None})


def propose(s, user: CurrentUser, r: IncidentRow, action_id: str, target: str, rationale: str) -> RecommendationRow:
    """An engineer proposes an allowlisted action. The same safety gate as the agent's
    proposals applies; risk and approval are taken from the allowlist, never from the request."""
    if LC.canonical(r.status) in LC.CLOSED_STATES:
        raise ProjectError(409, "The incident is closed; reopen it first.")
    if action_id not in ACTIONS:
        raise ProjectError(422, f"Unknown action. Allowed: {', '.join(sorted(ACTIONS))}.")
    services = set(case_meta(r.case_id).get("services") or r.affected_services)
    datastores: set[str] = set()
    try:
        g = importlib.import_module("aiops.topology.graph").app_graph(r.application)
        services |= set(g.nodes)
        datastores = {n for n, d in g.nodes(data=True) if d.get("datastore")}
    except ImportError:
        pass
    rec = Recommendation(incident_id=r.id, action_id=action_id, target=target, risk_level="low",
                         rationale=(rationale or "").strip(), steps=[ACTIONS[action_id].description])
    try:
        rec = check(rec, services, datastores, None)
    except SafetyViolation as e:
        raise ProjectError(422, f"Refused by the safety gate: {e}.")
    for old in r.recommendations:
        if old.status in ("awaiting_approval", "proposed"):
            old.status = "superseded"
    row = RecommendationRow(id=rec.recommendation_id, action_id=rec.action_id, target=rec.target, risk_level=rec.risk_level,
                            approval_required=rec.approval_required, steps=rec.steps, runbook_ref=None,
                            rationale=rec.rationale or f"Proposed by {user.email}", status=rec.status)
    r.recommendations.append(row)
    audit(s, r.id, user.email, "recommendation_proposed", action_id=rec.action_id, target=rec.target,
          risk=rec.risk_level, by="human")
    cur = LC.canonical(r.status)
    if rec.approval_required and "AWAITING_APPROVAL" in LC.TRANSITIONS[cur]:
        LC.change(s, r, "AWAITING_APPROVAL", "system", system=True)
    r.updated_at = time.time()
    return row


def _scope_sources(s, r: IncidentRow) -> list[str] | None:
    if not r.project_id:
        return None
    p = s.get(ProjectRow, r.project_id)
    return [p.dataset_variant] if p and p.dataset_variant else None


def investigate(s, user: CurrentUser, r: IncidentRow) -> dict:
    """(Re-)runs RCA and the investigation agent on this incident, using only its own case
    and project-scoped retrieval. The previous result is kept in the audit trail."""
    cur = LC.canonical(r.status)
    if cur not in LC.INVESTIGABLE:
        raise ProjectError(409, f"An incident that is {LC.LABEL[cur].lower()} cannot be investigated; reopen it first.")
    if not r.case_id:
        raise ProjectError(422, "This incident has no recorded case to investigate.")
    try:
        loader = importlib.import_module("aiops.data.loader")
        runner = importlib.import_module("aiops.detection.runner")
        pipeline = importlib.import_module("aiops.service.pipeline")
    except ImportError as e:
        raise ProjectError(503, f"Analysis features are unavailable on this server ({e}).")
    case = loader.load_case(r.case_id)
    all_events = runner.run_detection(case)
    events = [AnomalyEvent(anomaly_id=e.id, case_id=r.case_id, timestamp=e.timestamp, service=e.service,
                           signal_type=e.signal_type, detector=e.detector, metric_name=e.metric_name,
                           observed_value=e.observed_value, baseline_value=e.baseline_value, deviation=e.deviation,
                           score=e.score, severity=e.severity, log_snippets=e.log_snippets or [], count=e.count)
              for e in r.events]
    inc = Incident(incident_id=r.id, case_id=r.case_id, application=r.application, start_time=r.start_time,
                   end_time=r.end_time, affected_services=list(r.affected_services), events=events,
                   n_raw_alerts=r.n_raw_alerts, max_severity=r.severity)
    previous = None
    if r.rca is not None or r.investigation is not None:
        top = r.rca.candidates[0] if r.rca and r.rca.candidates else None
        previous = {"rca_status": r.rca.status if r.rca else None, "top": top.service if top else None,
                    "score": top.confidence if top else None,
                    "explanation": r.investigation.explanation if r.investigation else None,
                    "retrieved": [d.get("doc_id") for d in (r.investigation.retrieved if r.investigation else [])],
                    "steps": r.investigation.steps_taken if r.investigation else []}
        for obj in (r.rca, r.investigation):
            if obj is not None:
                s.delete(obj)
        for old in r.recommendations:
            if old.status in ("awaiting_approval", "proposed"):
                old.status = "superseded"
        s.flush()
        s.expire(r, ["rca", "investigation"])
        audit(s, r.id, user.email, "investigation_superseded", previous=previous)
    audit(s, r.id, user.email, "investigation_started", by="human")
    t0 = time.time()
    try:
        rca, inv = pipeline.investigate_and_persist(s, r, case, inc, r.estimated_onset, all_events,
                                                    knowledge_sources=_scope_sources(s, r))
    except Exception as e:                     # agent/RCA failure: keep the incident consistent, report it
        raise InvestigationFailed(f"{type(e).__name__}: {e}") from e
    r.updated_at = time.time()
    return {"incident_id": r.id, "rca_status": rca.status, "top": rca.top.service if rca.top else None,
            "recommendation": inv.recommendation.action_id, "seconds": round(time.time() - t0, 1),
            "replaced_previous": previous is not None}


class InvestigationFailed(RuntimeError):
    pass
