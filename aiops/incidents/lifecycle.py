"""P15 incident lifecycle: allowed statuses, transitions and who may make them.

    DETECTED → OPEN → INVESTIGATING → ROOT_CAUSE_IDENTIFIED → AWAITING_APPROVAL → REMEDIATING → RESOLVED
    plus FALSE_POSITIVE, REOPENED and CLOSED.

Rules
  * AWAITING_APPROVAL and REMEDIATING are set only by the system: the pipeline
    (a recommendation that needs approval) and the approval decision. A person
    cannot jump there by hand, so "remediating" always means a human approved.
  * RESOLVED, FALSE_POSITIVE, REOPENED and CLOSED need a note from a person;
    nothing is ever resolved because the AI recommended something.
  * Every change is written to the audit log (who, when, from, to, note).

Rows written before P15 use older names; they are read through LEGACY, never rewritten.
"""
from __future__ import annotations

import time

from aiops.db.audit import audit

STATUSES = ("DETECTED", "OPEN", "INVESTIGATING", "ROOT_CAUSE_IDENTIFIED", "AWAITING_APPROVAL", "REMEDIATING",
            "RESOLVED", "FALSE_POSITIVE", "REOPENED", "CLOSED")
LEGACY = {"RCA_READY": "ROOT_CAUSE_IDENTIFIED", "APPROVED": "REMEDIATING", "REJECTED": "ROOT_CAUSE_IDENTIFIED",
          "FAILED": "OPEN"}
LABEL = {"DETECTED": "Detected", "OPEN": "Open", "INVESTIGATING": "Investigating",
         "ROOT_CAUSE_IDENTIFIED": "Root cause identified", "AWAITING_APPROVAL": "Awaiting approval",
         "REMEDIATING": "Remediating", "RESOLVED": "Resolved", "FALSE_POSITIVE": "False positive",
         "REOPENED": "Reopened", "CLOSED": "Closed"}

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "DETECTED": ("OPEN", "FALSE_POSITIVE"),
    "OPEN": ("INVESTIGATING", "FALSE_POSITIVE", "CLOSED"),
    "INVESTIGATING": ("ROOT_CAUSE_IDENTIFIED", "AWAITING_APPROVAL", "OPEN", "FALSE_POSITIVE"),
    "ROOT_CAUSE_IDENTIFIED": ("AWAITING_APPROVAL", "REMEDIATING", "INVESTIGATING", "RESOLVED", "FALSE_POSITIVE"),
    "AWAITING_APPROVAL": ("REMEDIATING", "ROOT_CAUSE_IDENTIFIED", "INVESTIGATING"),
    "REMEDIATING": ("RESOLVED", "INVESTIGATING"),
    "RESOLVED": ("CLOSED", "REOPENED"),
    "FALSE_POSITIVE": ("REOPENED", "CLOSED"),
    "REOPENED": ("INVESTIGATING", "FALSE_POSITIVE"),
    "CLOSED": ("REOPENED",),
}
SYSTEM_ONLY = frozenset({"DETECTED", "AWAITING_APPROVAL", "REMEDIATING"})
NOTE_REQUIRED = frozenset({"RESOLVED", "FALSE_POSITIVE", "REOPENED", "CLOSED"})
CLOSED_STATES = frozenset({"RESOLVED", "FALSE_POSITIVE", "CLOSED"})
# states from which the investigation agent may be (re-)run
INVESTIGABLE = frozenset({"OPEN", "INVESTIGATING", "ROOT_CAUSE_IDENTIFIED", "AWAITING_APPROVAL", "REOPENED"})


class TransitionError(ValueError):
    pass


def canonical(status: str | None) -> str:
    s = (status or "OPEN").upper()
    return LEGACY.get(s, s if s in TRANSITIONS else "OPEN")


def stored_values(status: str) -> list[str]:
    """The values that may be stored for a canonical status (itself + legacy aliases), for SQL filters."""
    return [status] + [k for k, v in LEGACY.items() if v == status]


def manual_targets(status: str | None) -> list[str]:
    return [t for t in TRANSITIONS[canonical(status)] if t not in SYSTEM_ONLY]


def change(s, row, to: str, actor: str, note: str | None = None, system: bool = False) -> str:
    """Validates and applies a transition; returns the previous canonical status."""
    to = to.upper()
    frm = canonical(row.status)
    if to not in TRANSITIONS:
        raise TransitionError(f"Unknown status {to}.")
    if to == frm:
        raise TransitionError(f"The incident is already {LABEL[to].lower()}.")
    if to not in TRANSITIONS[frm]:
        allowed = ", ".join(LABEL[t] for t in (TRANSITIONS[frm] if system else manual_targets(frm))) or "none"
        raise TransitionError(f"Cannot change status from {LABEL[frm]} to {LABEL[to]}. Allowed next: {allowed}.")
    if not system and to in SYSTEM_ONLY:
        raise TransitionError(f"{LABEL[to]} is set by the approval workflow, not by hand.")
    note = (note or "").strip()
    if not system and to in NOTE_REQUIRED and len(note) < 5:
        raise TransitionError(f"Changing the status to {LABEL[to]} needs a note (at least 5 characters).")
    now = time.time()
    row.status, row.updated_at = to, now
    if to == "RESOLVED":
        row.resolved_at, row.resolution_note = now, note
    elif to == "REOPENED":
        row.resolved_at = None
    audit(s, row.id, actor, "status_changed", **{"from": frm, "to": to, "note": note or None,
                                                 "by": "system" if system else "human"})
    return frm
