"""P6.2 Action allowlist and safety gate.

The agent (LLM or template) may only choose an `action_id` from ACTIONS. No
free-form command is ever produced or executed. Every action has a fixed risk
level; anything above "low" requires human approval, and nothing is executed
against real infrastructure - an approved action is recorded as a dry run.
"""
from __future__ import annotations

from dataclasses import dataclass

from aiops.contracts import Recommendation


@dataclass(frozen=True)
class Action:
    action_id: str
    risk: str
    description: str
    targets_datastore_ok: bool = True
    read_only: bool = False


ACTIONS: dict[str, Action] = {a.action_id: a for a in [
    Action("collect_diagnostics", "low", "Collect profiles, thread/heap dumps, logs and connection lists from the target", read_only=True),
    Action("investigate_network", "low", "Inspect node/interface errors, mesh/proxy config and traffic-shaping or fault-injection rules", read_only=True),
    Action("manual_investigation", "low", "Escalate to the service owner with the evidence bundle; no automated change", read_only=True),
    Action("scale_out", "medium", "Add replicas to the target deployment"),
    Action("raise_resource_limits", "medium", "Raise CPU/memory/IO limits of the target", targets_datastore_ok=False),
    Action("restart_service", "medium", "Rolling restart of the target, one replica at a time", targets_datastore_ok=False),
    Action("reschedule_pod", "medium", "Move the target pod to a different node", targets_datastore_ok=False),
    Action("tune_connection_pool", "medium", "Cap/reuse connections and adjust pool and FD limits on the target"),
    Action("rollback_deployment", "high", "Roll the target back to its previous release", targets_datastore_ok=False),
]}

APPROVAL_REQUIRED = {"low": False, "medium": True, "high": True, "critical": True}


class SafetyViolation(ValueError):
    pass


def check(rec: Recommendation, known_services: set[str], datastores: set[str], runbook_actions: list[str] | None) -> Recommendation:
    """Validate a proposed recommendation. Raises SafetyViolation, or returns
    the recommendation with risk/approval fields set from the allowlist (the
    proposer can never lower the risk of an action)."""
    a = ACTIONS.get(rec.action_id)
    if a is None:
        raise SafetyViolation(f"action '{rec.action_id}' is not on the allowlist")
    if rec.target not in known_services:
        raise SafetyViolation(f"target '{rec.target}' is not a known service of this application")
    if rec.target in datastores and not a.targets_datastore_ok:
        raise SafetyViolation(f"'{rec.action_id}' on datastore '{rec.target}' is not allowed automatically")
    if runbook_actions and rec.action_id not in runbook_actions and not a.read_only:
        raise SafetyViolation(f"'{rec.action_id}' is not among the retrieved runbook's actions {runbook_actions}")
    rec.risk_level = a.risk
    rec.approval_required = APPROVAL_REQUIRED[a.risk]
    rec.status = "awaiting_approval" if rec.approval_required else "proposed"
    return rec
