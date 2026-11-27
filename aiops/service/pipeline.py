"""P7.2 Orchestrator: replay a case end-to-end and persist everything.

replay case -> detect -> correlate -> (per incident) RCA -> agent (pauses at
approval) -> DB. `decide()` applies an engineer's approve/reject.

Ground truth is never read here.
"""
from __future__ import annotations

import time

from sqlalchemy import select

from aiops.agent.graph import resume, start_investigation
from aiops.contracts import SEVERITY_ORDER, ApprovalDecision, Incident, RCAResult
from aiops.correlation.grouping import correlate
from aiops.data.harmonize import app_services
from aiops.data.loader import load_case
from aiops.db.models import (AnomalyEventRow, ApprovalRow, AuditRow, EvidenceRow, IncidentRow, InvestigationRow,
                             RCACandidateRow, RCAResultRow, RecommendationRow)
from aiops.db.session import session_scope
from aiops.detection.runner import estimated_onset, run_detection, trigger_detectors
from aiops.rca.engine import run_rca
from aiops.topology.graph import app_graph
from aiops.db.audit import audit  # noqa: F401  (re-exported for callers)
from aiops.incidents import lifecycle as LC

INVESTIGATE_MIN_SEVERITY = "warning"


def _persist_incident(s, inc: Incident, source: str, onset: float, project_id: str | None = None):
    row = IncidentRow(id=inc.incident_id, case_id=inc.case_id, source_dataset=source, application=inc.application,
                      project_id=project_id,
                      start_time=inc.start_time, end_time=inc.end_time, estimated_onset=onset,
                      severity=inc.max_severity, status=inc.status, affected_services=inc.affected_services,
                      n_raw_alerts=inc.n_raw_alerts, n_events=len(inc.events), created_at=time.time())
    for e in inc.events:
        row.events.append(AnomalyEventRow(
            id=e.anomaly_id, timestamp=e.timestamp, service=e.service, signal_type=e.signal_type,
            detector=e.detector, metric_name=e.metric_name, observed_value=e.observed_value,
            baseline_value=e.baseline_value, deviation=e.deviation, score=e.score, severity=e.severity,
            count=e.count, log_snippets=e.log_snippets))
    s.add(row)
    return row


def _persist_rca(row: IncidentRow, rca: RCAResult):
    r = RCAResultRow(method=rca.method, status=rca.status, anomaly_time=rca.anomaly_time, confidence=rca.confidence,
                     causal_path=rca.causal_path, affected_services=rca.affected_services,
                     evidence_limitations=rca.evidence_limitations, predicted_fault_type=rca.predicted_fault_type,
                     fault_type_confidence=rca.fault_type_confidence)
    for c in rca.candidates:
        r.candidates.append(RCACandidateRow(rank=c.rank, service=c.service, score=c.score, confidence=c.confidence,
                                            reason_codes=c.reason_codes, features=c.features))
    for e in rca.evidence:
        r.evidence.append(EvidenceRow(evidence_id=e.evidence_id, type=e.type, service=e.service, summary=e.summary,
                                      timestamp=e.timestamp, value=e.value, baseline=e.baseline))
    row.rca = r


def investigate_and_persist(s, row: IncidentRow, case, inc: Incident, onset: float, events, method: str = "evidence",
                            knowledge_sources: list[str] | None = None):
    """RCA + agent for one incident, persisted onto `row` (shared by batch
    replay and live mode). `case` holds only the telemetry visible at
    investigation time. Returns (rca, investigation)."""
    app = case.application
    g = app_graph(app)
    datastores = [n for n, d in g.nodes(data=True) if d.get("datastore")]
    if LC.canonical(row.status) != "INVESTIGATING":
        LC.change(s, row, "INVESTIGATING", "rca-engine", system=True)
    rca = run_rca(case, onset, events, inc.incident_id, method=method)
    _persist_rca(row, rca)
    if rca.status == "completed" and rca.top is not None:      # inconclusive RCA stays INVESTIGATING
        LC.change(s, row, "ROOT_CAUSE_IDENTIFIED", "rca-engine", system=True)
    audit(s, inc.incident_id, "rca-engine", "rca_completed", status=rca.status,
           top=rca.top.service if rca.top else None, confidence=rca.confidence)
    thread_id, inv = start_investigation(inc, rca, app, list(app_services(app)), datastores, knowledge_sources)
    row.thread_id = thread_id
    row.investigation = InvestigationRow(
        explanation=inv.explanation, llm_used=inv.llm_used, llm_model=inv.llm_model,
        grounding=inv.grounding, retrieved=[d.model_dump() for d in inv.retrieved],
        steps_taken=inv.steps_taken, created_at=time.time())
    rec = inv.recommendation
    row.recommendations.append(RecommendationRow(
        id=rec.recommendation_id, action_id=rec.action_id, target=rec.target, risk_level=rec.risk_level,
        approval_required=rec.approval_required, steps=rec.steps, runbook_ref=rec.runbook_ref,
        rationale=rec.rationale, status=rec.status))
    if rec.approval_required:      # only when a human decision is actually needed (F3)
        LC.change(s, row, "AWAITING_APPROVAL", "agent", system=True)
    row.updated_at = time.time()
    audit(s, inc.incident_id, "agent", "recommendation_proposed", action_id=rec.action_id,
           target=rec.target, risk=rec.risk_level, llm_used=inv.llm_used)
    return rca, inv


def open_incident(s, inc: Incident, source: str, onset: float, actor: str, project_id: str | None = None,
                  **audit_detail) -> IncidentRow:
    row = _persist_incident(s, inc, source, onset, project_id)
    if project_id:
        audit_detail["project_id"] = project_id
    audit(s, inc.incident_id, actor, "incident_opened", severity=inc.max_severity,
           raw_alerts=inc.n_raw_alerts, **audit_detail)
    return row


def find_duplicate(s, inc: Incident, project_id: str | None) -> IncidentRow | None:
    """An incident of the same project scope, same case, starting within 60 s and sharing a
    service is the same underlying event (detection is deterministic, so a replay of a case
    produces identical incidents)."""
    q = select(IncidentRow).where(IncidentRow.case_id == inc.case_id,
                                  IncidentRow.project_id.is_(None) if project_id is None else IncidentRow.project_id == project_id,
                                  IncidentRow.start_time.between(inc.start_time - 60, inc.start_time + 60))
    for row in s.scalars(q):
        if set(row.affected_services) & set(inc.affected_services):
            return row
    return None


def process_case(case_id: str, method: str = "evidence", actor: str = "system", project_id: str | None = None,
                 knowledge_sources: list[str] | None = None) -> list[str]:
    """Batch replay: detection over the whole recorded case at once.
    project_id/knowledge_sources (P14): incidents belong to that dataset-variant project and
    retrieval of past incidents is limited to those variants. Defaults = the original project."""
    t0 = time.time()
    case = load_case(case_id)
    app = case.application
    events = run_detection(case)
    incidents = correlate(events, app, app_graph(app), case_id, trigger=trigger_detectors())
    ids = []
    with session_scope() as s:
        for inc in incidents:
            dup = find_duplicate(s, inc, project_id)
            if dup is not None:            # the same underlying event was already recorded in this scope (F2)
                ids.append(dup.id)
                audit(s, dup.id, actor, "duplicate_suppressed", case_id=case_id, mode="batch")
                continue
            onset = estimated_onset(inc, app)
            row = open_incident(s, inc, case.source, onset, actor, project_id=project_id, case_id=case_id,
                                mode="batch")
            ids.append(inc.incident_id)
            if SEVERITY_ORDER[inc.max_severity] < SEVERITY_ORDER[INVESTIGATE_MIN_SEVERITY]:
                continue
            investigate_and_persist(s, row, case, inc, onset, events, method, knowledge_sources)
    print(f"[pipeline] {case_id}: {len(events)} events -> {len(incidents)} incident(s) ({time.time()-t0:.1f}s)")
    return ids


def decide(recommendation_id: str, decision: str, reviewer: str, comment: str = "") -> dict:
    with session_scope() as s:
        rec = s.get(RecommendationRow, recommendation_id)
        if rec is None:
            raise KeyError(recommendation_id)
        if rec.status not in ("awaiting_approval", "proposed"):
            raise ValueError(f"recommendation already {rec.status}")
        inc = s.get(IncidentRow, rec.incident_id)
        if LC.canonical(inc.status) in LC.CLOSED_STATES:      # F8: no decisions on a closed incident
            raise ValueError(f"incident is {LC.LABEL[LC.canonical(inc.status)].lower()}; reopen it first")
        d = ApprovalDecision(recommendation_id=recommendation_id, decision=decision, reviewer=reviewer, comment=comment)
        resumed = resume(inc.thread_id, d) if inc.thread_id else None
        if resumed is not None:
            rec.status = resumed.status
        else:   # agent thread gone (API restarted): apply the same rule directly
            rec.status = "dry_run_executed" if decision == "approve" else "rejected"
        s.add(ApprovalRow(recommendation_id=recommendation_id, decision=decision, reviewer=reviewer,
                          comment=comment, decided_at=d.decided_at))
        audit(s, inc.id, reviewer, f"recommendation_{decision}d", recommendation_id=recommendation_id,
               comment=comment, via_agent_thread=resumed is not None)
        # F4: approval moves the incident to REMEDIATING (dry run recorded; a person still has to verify and
        # resolve it); rejection returns it to ROOT_CAUSE_IDENTIFIED. Not a valid move -> status unchanged.
        # F7: approving a read-only diagnostic (collect_diagnostics, investigate_network, ...) is not remediation
        from aiops.agent.actions import ACTIONS
        read_only = bool(ACTIONS.get(rec.action_id) and ACTIONS[rec.action_id].read_only)
        target = ("REMEDIATING" if not read_only else None) if decision == "approve" else "ROOT_CAUSE_IDENTIFIED"
        if target and target in LC.TRANSITIONS[LC.canonical(inc.status)]:
            LC.change(s, inc, target, reviewer, comment or None, system=True)
        inc.updated_at = time.time()
        if decision == "approve":
            audit(s, inc.id, "executor", "dry_run_execution", action_id=rec.action_id, target=rec.target,
                   note="dry run only - no infrastructure was changed")
        return {"recommendation_id": recommendation_id, "status": rec.status, "incident_status": LC.canonical(inc.status)}
