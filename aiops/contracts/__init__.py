"""Data contracts shared by every module (Pydantic v2).

These are the stable boundaries between Detection -> Correlation -> RCA ->
Agent -> API/Dashboard. A module may change internally without changing
these. All timestamps are Unix epoch seconds (float, UTC).
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "warning", "critical"]
SignalType = Literal["metric", "log", "trace"]
SEVERITY_ORDER = {"info": 0, "warning": 1, "critical": 2}


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


class AnomalyEvent(BaseModel):
    anomaly_id: str = Field(default_factory=lambda: new_id("AN"))
    case_id: str | None = None
    timestamp: float
    service: str
    signal_type: SignalType
    detector: str
    metric_name: str | None = None
    observed_value: float | None = None
    baseline_value: float | None = None
    deviation: float | None = None              # robust z / normalised shift
    score: float = Field(ge=0.0, le=1.0)
    severity: Severity = "info"
    fingerprint: str = ""
    log_snippets: list[str] = Field(default_factory=list)
    trace_refs: list[str] = Field(default_factory=list)
    count: int = 1                               # duplicates collapsed into this event

    def model_post_init(self, _ctx: Any) -> None:
        if not self.fingerprint:
            # includes the detector: repeats of the SAME detector collapse; agreement
            # between different detectors is kept as separate (corroborating) events
            self.fingerprint = f"{self.service}:{self.signal_type}:{self.metric_name or '-'}:{self.detector}"


class Incident(BaseModel):
    incident_id: str = Field(default_factory=lambda: new_id("INC"))
    case_id: str | None = None
    application: str
    start_time: float
    end_time: float
    affected_services: list[str]
    events: list[AnomalyEvent]
    n_raw_alerts: int
    max_severity: Severity
    status: Literal["OPEN", "INVESTIGATING", "RCA_READY", "AWAITING_APPROVAL",
                    "APPROVED", "REJECTED", "RESOLVED", "FAILED"] = "OPEN"


class Evidence(BaseModel):
    evidence_id: str
    type: Literal["metric", "log", "trace", "topology"]
    service: str
    summary: str
    timestamp: float | None = None
    value: float | None = None
    baseline: float | None = None


class RCACandidate(BaseModel):
    rank: int
    service: str
    score: float
    confidence: float = Field(ge=0.0, le=1.0)
    reason_codes: list[str] = Field(default_factory=list)
    features: dict[str, float] = Field(default_factory=dict)


class RCAResult(BaseModel):
    incident_id: str
    method: str
    status: Literal["completed", "ambiguous", "insufficient_evidence", "failed"]
    anomaly_time: float
    candidates: list[RCACandidate]
    confidence: float = Field(ge=0.0, le=1.0)
    affected_services: list[str]
    causal_path: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    evidence_limitations: list[str] = Field(default_factory=list)
    predicted_fault_type: str | None = None
    fault_type_confidence: float | None = None

    @property
    def top(self) -> RCACandidate | None:
        return self.candidates[0] if self.candidates else None


class RetrievedDoc(BaseModel):
    doc_id: str
    kind: Literal["runbook", "app_note", "incident"]
    title: str
    score: float
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


RiskLevel = Literal["low", "medium", "high", "critical"]


class Recommendation(BaseModel):
    recommendation_id: str = Field(default_factory=lambda: new_id("REC"))
    incident_id: str
    action_id: str
    target: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel
    approval_required: bool = True
    steps: list[str] = Field(default_factory=list)
    runbook_ref: str | None = None
    rationale: str = ""
    status: Literal["proposed", "awaiting_approval", "approved", "rejected", "blocked",
                    "dry_run_executed"] = "proposed"


class Investigation(BaseModel):
    incident_id: str
    explanation: str
    llm_used: bool
    llm_model: str | None = None
    retrieved: list[RetrievedDoc] = Field(default_factory=list)
    recommendation: Recommendation | None = None
    grounding: dict[str, Any] = Field(default_factory=dict)
    steps_taken: list[str] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)


class ApprovalDecision(BaseModel):
    recommendation_id: str
    decision: Literal["approve", "reject"]
    reviewer: str = "engineer"
    comment: str = ""
    decided_at: float = Field(default_factory=time.time)
