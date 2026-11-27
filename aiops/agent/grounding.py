"""P6.5 Grounding check for generated explanations.

Rule-based and conservative:
  * every service name mentioned must be one of the application's services
    AND appear in the RCA candidates / evidence / causal path, or in a
    retrieved knowledge document (e.g. a similar past incident) that the
    explanation is allowed to cite
  * every evidence id cited ([E7]) must exist in the evidence bundle
  * every metric name mentioned must be one present in the evidence
Anything else is reported as an ungrounded claim.
"""
from __future__ import annotations

import re

from aiops.contracts import RCAResult
from aiops.data.harmonize import CANONICAL_METRICS


def check(text: str, rca: RCAResult, app_services: list[str], knowledge_texts: list[str] | None = None) -> dict:
    allowed_services = {c.service for c in rca.candidates} | set(rca.causal_path) | \
                       {e.service for e in rca.evidence} | set(rca.affected_services)
    for e in rca.evidence:   # services named inside evidence text (e.g. callers listed in topology items)
        allowed_services |= {s for s in app_services if s in e.summary}
    knowledge_services = {s for t in (knowledge_texts or []) for s in app_services if s in t}
    allowed_services |= knowledge_services
    evidence_ids = {e.evidence_id for e in rca.evidence}
    evidence_metrics = {m for m in CANONICAL_METRICS if any(m in e.summary for e in rca.evidence)}

    # longest names first so "ts-order-other-service" is not counted as "ts-order-service"
    mentioned, scrub = set(), text
    for s in sorted(app_services, key=len, reverse=True):
        if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", scrub):
            mentioned.add(s)
            scrub = re.sub(rf"(?<![\w-]){re.escape(s)}(?![\w-])", " ", scrub)
    cited = set(re.findall(r"\[(E\d+)\]", text))
    metrics = {m for m in CANONICAL_METRICS if re.search(rf"\b{m}\b", text)}

    bad_services = sorted(mentioned - allowed_services)
    bad_ids = sorted(cited - evidence_ids)
    bad_metrics = sorted(metrics - evidence_metrics)
    return {
        "grounded": not (bad_services or bad_ids or bad_metrics),
        "services_mentioned": sorted(mentioned), "ungrounded_services": bad_services,
        "evidence_cited": sorted(cited), "unknown_evidence_ids": bad_ids,
        "ungrounded_metrics": bad_metrics,
    }
