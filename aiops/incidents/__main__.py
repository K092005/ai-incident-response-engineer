"""Incident maintenance commands.

    python -m aiops.incidents repair-statuses            # dry run: list what would change
    python -m aiops.incidents repair-statuses --apply    # change it (audit-logged)

repair-statuses: before Phase 15 the pipeline set every investigated incident to
AWAITING_APPROVAL, even when the recommendation was a read-only, low-risk action that
needs no approval (F3). Those rows have no pending approval request. This moves each of
them to the status the current rules give (ROOT_CAUSE_IDENTIFIED when the RCA completed
with a top candidate, otherwise INVESTIGATING) through the normal lifecycle, so every
change is a status_changed audit entry with a note. Nothing else is touched.
"""
from __future__ import annotations

import argparse

from sqlalchemy import select

from aiops.db.models import IncidentRow
from aiops.db.session import session_scope
from aiops.incidents import lifecycle as LC

ACTOR = "system-repair"
NOTE = "Corrected: no approval was pending (record written before the Phase 15 approval rule)."


def stale_awaiting(s) -> list[tuple[IncidentRow, str]]:
    out = []
    for r in s.scalars(select(IncidentRow).where(IncidentRow.status == "AWAITING_APPROVAL")):
        if any(x.status == "awaiting_approval" for x in r.recommendations):
            continue                                    # a real approval request is open: correct as it is
        done = r.rca is not None and r.rca.status == "completed" and bool(r.rca.candidates)
        out.append((r, "ROOT_CAUSE_IDENTIFIED" if done else "INVESTIGATING"))
    return out


def repair_statuses(apply: bool) -> list[dict]:
    with session_scope() as s:
        rows = stale_awaiting(s)
        report = [{"incident": r.id, "project_id": r.project_id, "to": to} for r, to in rows]
        if apply:
            for r, to in rows:
                LC.change(s, r, to, ACTOR, NOTE, system=True)
        return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m aiops.incidents", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("repair-statuses", help="fix AWAITING_APPROVAL rows that have no pending approval (dry run by default)")
    rp.add_argument("--apply", action="store_true", help="write the changes (each one is audit-logged)")
    a = ap.parse_args(argv)
    if a.cmd == "repair-statuses":
        rows = repair_statuses(a.apply)
        for x in rows:
            print(f"{x['incident']}  {x['project_id'] or 'original'}  AWAITING_APPROVAL -> {x['to']}")
        print(f"{len(rows)} incident(s) {'changed' if a.apply else 'would change (dry run; add --apply)'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
