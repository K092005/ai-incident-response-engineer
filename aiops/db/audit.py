"""Audit-log writer shared by the pipeline, sign-in and projects (no heavy imports)."""
from __future__ import annotations

import time

from aiops.db.models import AuditRow


def audit(s, incident_id, actor, action, **detail):
    s.add(AuditRow(ts=time.time(), incident_id=incident_id, actor=actor, action=action, detail=detail))
