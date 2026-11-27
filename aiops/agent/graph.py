"""P6.3 Investigation agent as a LangGraph state machine.

    validate -> summarize -> retrieve -> reason -> plan -> safety -> await_approval -> record

* reason   : Claude with structured output when available, otherwise the
             deterministic template; the result is grounding-checked and an
             ungrounded LLM answer is replaced by the template.
* safety   : allowlist / target / runbook consistency (agent.actions)
* await_approval : LangGraph interrupt - the graph pauses until an engineer
             approves or rejects (resume via `resume()`).
* record   : approved actions are recorded as a DRY RUN only; nothing is
             executed against infrastructure.
The LLM never decides the root cause - it explains the deterministic RCA.
"""
from __future__ import annotations

import time
import uuid
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from aiops.agent import actions, grounding, llm, templates
from aiops.contracts import (ApprovalDecision, Incident, Investigation, RCAResult, Recommendation,
                             RetrievedDoc)
from aiops.knowledge.history import FAULT_TEXT
from aiops.knowledge.index import kb

MAX_STEPS = 20


class State(TypedDict, total=False):
    incident: dict
    rca: dict
    application: str
    app_services: list[str]
    datastores: list[str]
    context: dict
    runbook: dict | None
    similar: list[dict]
    app_note: dict | None
    draft: dict
    llm_used: bool
    llm_model: str | None
    grounding: dict
    recommendation: dict
    decision: dict | None
    steps: list[str]
    knowledge_sources: list[str] | None     # P14: restrict past-incident retrieval to these dataset variants
    errors: list[str]


def _log(state: State, step: str) -> list[str]:
    return state.get("steps", []) + [step]


def validate(state: State) -> dict:
    rca = RCAResult(**state["rca"])
    errs = list(state.get("errors", []))
    if not rca.candidates:
        errs.append("RCA returned no candidates; escalating to manual investigation")
    return {"steps": _log(state, f"validate: RCA status={rca.status}, {len(rca.candidates)} candidates"),
            "errors": errs}


def summarize(state: State) -> dict:
    rca = RCAResult(**state["rca"])
    inc = Incident(**state["incident"])
    ctx = {
        "application": state["application"],
        "incident": {"id": inc.incident_id, "severity": inc.max_severity,
                     "affected_services": inc.affected_services[:10], "raw_alerts": inc.n_raw_alerts},
        "rca": {"status": rca.status, "method": rca.method,
                "candidates": [{"rank": c.rank, "service": c.service, "confidence": round(c.confidence, 3),
                                "reason_codes": c.reason_codes} for c in rca.candidates[:5]],
                "causal_path": rca.causal_path,
                "predicted_fault_type": rca.predicted_fault_type,
                "fault_type_confidence": rca.fault_type_confidence,
                "evidence_limitations": rca.evidence_limitations},
        "evidence": [{"id": e.evidence_id, "type": e.type, "service": e.service, "summary": e.summary}
                     for e in rca.evidence[:15]],
    }
    return {"context": ctx, "steps": _log(state, f"summarize: {len(ctx['evidence'])} evidence items")}


def retrieve_docs(rca: RCAResult, application: str, datastores: set[str],
                  sources: list[str] | None = None) -> tuple[list[RetrievedDoc], list[RetrievedDoc]]:
    """Runbooks (best first) and similar past incidents for an RCA result."""
    top = rca.top
    k = kb()
    fault = FAULT_TEXT.get(rca.predicted_fault_type or "", "")
    symptoms = "; ".join(e.summary for e in rca.evidence[:4])
    if top and top.service in datastores:
        query = f"datastore database slowdown {top.service}. {symptoms}"
    else:
        query = f"{fault} in {top.service if top else 'a service'}. {symptoms}"
    runbooks = k.search(query, k=3, kinds=["runbook"], mmr_lambda=None)
    if rca.status != "completed" and not any(r.doc_id == "RB-GENERIC" for r in runbooks):
        gen = k.get("RB-GENERIC")
        if gen:
            runbooks.append(RetrievedDoc(doc_id=gen["doc_id"], kind="runbook", title=gen["title"], score=0.0,
                                         text=gen["text"], metadata=gen["metadata"]))
    similar = k.search(query, k=3, kinds=["incident"], application=application,
                       fault_type=rca.predicted_fault_type, mmr_lambda=None, sources=sources)
    # Historical knowledge: if past incidents with the SAME root-cause service
    # agree on a runbook, prefer it (they are train-split cases only).
    same_root = [s for s in similar if top and s.metadata.get("root_cause_service") == top.service]
    if same_root and not rca.predicted_fault_type:
        voted = same_root[0].metadata.get("runbook")
        if voted and voted != (runbooks[0].doc_id if runbooks else None):
            doc = k.get(voted)
            if doc:
                runbooks = [r for r in runbooks if r.doc_id != voted]
                runbooks.insert(0, RetrievedDoc(doc_id=doc["doc_id"], kind="runbook", title=doc["title"],
                                                score=same_root[0].score, text=doc["text"],
                                                metadata={**doc["metadata"], "chosen_by": f"past incident {same_root[0].doc_id}"}))
    return runbooks, similar[:2]


def retrieve(state: State) -> dict:
    rca = RCAResult(**state["rca"])
    k = kb()
    runbooks, similar = retrieve_docs(rca, state["application"], set(state.get("datastores", [])),
                                      state.get("knowledge_sources"))
    notes = k.search(state["application"], k=1, kinds=["app_note"], application=state["application"])
    ctx = dict(state["context"])
    ctx["retrieved_runbooks"] = [{"id": r.doc_id, "title": r.title, "text": r.text[:2500],
                                  "allowed_actions": r.metadata.get("action_ids", [])} for r in runbooks[:2]]
    ctx["similar_past_incidents"] = [{"id": s.doc_id, "text": s.text} for s in similar]
    ctx["application_notes"] = notes[0].text[:2000] if notes else ""
    ctx["allowed_actions"] = {a.action_id: f"{a.description} (risk: {a.risk})" for a in actions.ACTIONS.values()}
    return {"context": ctx, "runbook": runbooks[0].model_dump() if runbooks else None,
            "similar": [s.model_dump() for s in similar], "app_note": notes[0].model_dump() if notes else None,
            "steps": _log(state, f"retrieve: runbook={runbooks[0].doc_id if runbooks else None}, "
                                 f"{len(similar)} similar incidents")}


def reason(state: State) -> dict:
    rca = RCAResult(**state["rca"])
    runbook = RetrievedDoc(**state["runbook"]) if state.get("runbook") else None
    similar = [RetrievedDoc(**s) for s in state.get("similar", [])]
    errs = list(state.get("errors", []))
    draft, used, model = None, False, None
    knowledge = ([runbook.title, runbook.text] if runbook else []) + [f"{d.title} {d.text}" for d in similar]
    if llm.available():
        draft = llm.investigate(state["context"])
        if draft is not None:
            used, model = True, draft.pop("_model", llm.model_name())
            g = grounding.check(draft["explanation"], rca, state["app_services"], knowledge)
            if not g["grounded"]:
                errs.append(f"LLM explanation failed grounding check {g}; using template")
                draft, used, model = None, False, None
    if draft is None:
        draft = templates.explain(rca, runbook, similar)
    g = grounding.check(draft["explanation"], rca, state["app_services"], knowledge)
    return {"draft": draft, "llm_used": used, "llm_model": model, "grounding": g, "errors": errs,
            "steps": _log(state, f"reason: {'LLM ' + str(model) if used else 'template explainer'}, "
                                 f"grounded={g['grounded']}")}


def plan(state: State) -> dict:
    d = state["draft"]
    inc = Incident(**state["incident"])
    rb = state.get("runbook") or {}
    rec = Recommendation(incident_id=inc.incident_id, action_id=d["action_id"], target=d.get("target") or "",
                         steps=d.get("steps", []), runbook_ref=rb.get("doc_id"), rationale=d["explanation"][:500],
                         risk_level="low")
    return {"recommendation": rec.model_dump(), "steps": _log(state, f"plan: {rec.action_id} on {rec.target}")}


def safety(state: State) -> dict:
    rec = Recommendation(**state["recommendation"])
    rb = state.get("runbook") or {}
    errs = list(state.get("errors", []))
    try:
        rec = actions.check(rec, set(state["app_services"]), set(state.get("datastores", [])),
                            rb.get("metadata", {}).get("action_ids"))
        note = f"safety: passed (risk={rec.risk_level}, approval_required={rec.approval_required})"
    except actions.SafetyViolation as e:
        errs.append(f"safety gate blocked proposal: {e}")
        target = rec.target if rec.target in set(state["app_services"]) else ""
        rec = Recommendation(incident_id=rec.incident_id, action_id="collect_diagnostics" if target else "manual_investigation",
                             target=target or (state["app_services"][0] if state["app_services"] else ""),
                             steps=["Collect diagnostics and escalate to the service owner."],
                             runbook_ref=rec.runbook_ref, rationale=rec.rationale, risk_level="low")
        rec = actions.check(rec, set(state["app_services"]), set(), None)
        note = f"safety: BLOCKED original proposal, replaced with {rec.action_id}"
    return {"recommendation": rec.model_dump(), "errors": errs, "steps": _log(state, note)}


def await_approval(state: State) -> dict:
    rec = state["recommendation"]
    decision = interrupt({"recommendation_id": rec["recommendation_id"], "action_id": rec["action_id"],
                          "target": rec["target"], "risk_level": rec["risk_level"]})
    return {"decision": decision, "steps": _log(state, f"approval: {decision.get('decision')} by {decision.get('reviewer')}")}


def record(state: State) -> dict:
    rec = Recommendation(**state["recommendation"])
    d = state.get("decision") or {}
    if d.get("decision") == "approve":
        rec.status = "dry_run_executed"
        note = f"record: DRY RUN - would execute {rec.action_id} on {rec.target} (no real infrastructure touched)"
    else:
        rec.status = "rejected"
        note = "record: recommendation rejected; incident stays open for manual handling"
    return {"recommendation": rec.model_dump(), "steps": _log(state, note)}


def build_graph():
    g = StateGraph(State)
    for name, fn in [("validate", validate), ("summarize", summarize), ("retrieve", retrieve), ("reason", reason),
                     ("plan", plan), ("safety", safety), ("await_approval", await_approval), ("record", record)]:
        g.add_node(name, fn)
    g.add_edge(START, "validate")
    for a, b in [("validate", "summarize"), ("summarize", "retrieve"), ("retrieve", "reason"), ("reason", "plan"),
                 ("plan", "safety"), ("safety", "await_approval"), ("await_approval", "record"), ("record", END)]:
        g.add_edge(a, b)
    return g.compile(checkpointer=InMemorySaver())


_GRAPH = None


def graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def _to_investigation(state: dict) -> Investigation:
    inc = state["incident"]
    retrieved = ([RetrievedDoc(**state["runbook"])] if state.get("runbook") else []) + \
                [RetrievedDoc(**s) for s in state.get("similar", [])]
    return Investigation(incident_id=inc["incident_id"], explanation=state["draft"]["explanation"],
                         llm_used=state.get("llm_used", False), llm_model=state.get("llm_model"),
                         retrieved=retrieved, recommendation=Recommendation(**state["recommendation"]),
                         grounding=state.get("grounding", {}),
                         steps_taken=state.get("steps", []) + [f"error: {e}" for e in state.get("errors", [])])


def start_investigation(incident: Incident, rca: RCAResult, application: str, app_services: list[str],
                        datastores: list[str], knowledge_sources: list[str] | None = None) -> tuple[str, Investigation]:
    """Runs the graph up to the approval interrupt. Returns (thread_id, investigation)."""
    thread_id = f"T-{uuid.uuid4().hex[:12]}"
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}
    graph().invoke({"incident": incident.model_dump(), "rca": rca.model_dump(), "application": application,
                    "app_services": app_services, "datastores": datastores, "steps": [], "errors": [],
                    "knowledge_sources": knowledge_sources}, cfg)
    state = graph().get_state(cfg).values
    return thread_id, _to_investigation(state)


def resume(thread_id: str, decision: ApprovalDecision) -> Recommendation | None:
    """Resume a paused investigation with the engineer's decision. Returns
    None if the thread is unknown (e.g. the API process was restarted) - the
    caller then records the decision directly."""
    cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}
    try:
        snap = graph().get_state(cfg)
    except Exception:
        return None
    if not snap or not snap.next:
        return None
    graph().invoke(Command(resume=decision.model_dump()), cfg)
    return Recommendation(**graph().get_state(cfg).values["recommendation"])
