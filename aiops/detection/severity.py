"""P2.6 Severity rules (deliberately rule-based so they are auditable).

critical : score >= 0.9, or score >= 0.75 on a user-facing service, or
           score >= 0.75 for an error signal (error-rate metric, trace errors,
           error-like log template)
warning  : score >= 0.6
info     : otherwise
"""
from __future__ import annotations

from aiops.contracts import AnomalyEvent


def is_error_signal(e: AnomalyEvent) -> bool:
    name = e.metric_name or ""
    if e.signal_type == "metric":
        return name == "error"
    if e.signal_type == "trace":
        return name.startswith("errors:")
    return any(s for s in e.log_snippets if any(k in s.lower() for k in ("error", "exception", "fail", "timeout")))


def assign(events: list[AnomalyEvent], user_facing: set[str]) -> list[AnomalyEvent]:
    for e in events:
        if e.score >= 0.9 or (e.score >= 0.75 and (e.service in user_facing or is_error_signal(e))):
            e.severity = "critical"
        elif e.score >= 0.6:
            e.severity = "warning"
        else:
            e.severity = "info"
    return events
