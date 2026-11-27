"""P7.1 Relational schema (SQLAlchemy 2.0). Works on MySQL 8 and SQLite.

incidents 1-* anomaly_events
incidents 1-1 rca_results 1-* rca_candidates, 1-* evidence
incidents 1-1 investigations
incidents 1-* recommendations 1-* approvals
audit_log: every state transition, decision, dry-run execution and sign-in
users 1-* auth_sessions
"""
from __future__ import annotations

import time

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class IncidentRow(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str | None] = mapped_column(String(128), index=True)
    source_dataset: Mapped[str | None] = mapped_column(String(16))
    application: Mapped[str] = mapped_column(String(64))
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    estimated_onset: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), index=True)
    affected_services: Mapped[list] = mapped_column(JSON)
    n_raw_alerts: Mapped[int] = mapped_column(Integer)
    n_events: Mapped[int] = mapped_column(Integer)
    thread_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

    events: Mapped[list["AnomalyEventRow"]] = relationship(back_populates="incident", cascade="all, delete-orphan")
    rca: Mapped["RCAResultRow | None"] = relationship(back_populates="incident", cascade="all, delete-orphan", uselist=False)
    investigation: Mapped["InvestigationRow | None"] = relationship(back_populates="incident", cascade="all, delete-orphan", uselist=False)
    recommendations: Mapped[list["RecommendationRow"]] = relationship(back_populates="incident", cascade="all, delete-orphan")


class AnomalyEventRow(Base):
    __tablename__ = "anomaly_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    service: Mapped[str] = mapped_column(String(128))
    signal_type: Mapped[str] = mapped_column(String(16))
    detector: Mapped[str] = mapped_column(String(32))
    metric_name: Mapped[str | None] = mapped_column(String(256))
    observed_value: Mapped[float | None] = mapped_column(Float)
    baseline_value: Mapped[float | None] = mapped_column(Float)
    deviation: Mapped[float | None] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(16))
    count: Mapped[int] = mapped_column(Integer, default=1)
    log_snippets: Mapped[list] = mapped_column(JSON, default=list)
    incident: Mapped[IncidentRow] = relationship(back_populates="events")


class RCAResultRow(Base):
    __tablename__ = "rca_results"
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True)
    method: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    anomaly_time: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    causal_path: Mapped[list] = mapped_column(JSON)
    affected_services: Mapped[list] = mapped_column(JSON)
    evidence_limitations: Mapped[list] = mapped_column(JSON)
    predicted_fault_type: Mapped[str | None] = mapped_column(String(64))
    fault_type_confidence: Mapped[float | None] = mapped_column(Float)
    incident: Mapped[IncidentRow] = relationship(back_populates="rca")
    candidates: Mapped[list["RCACandidateRow"]] = relationship(cascade="all, delete-orphan", order_by="RCACandidateRow.rank")
    evidence: Mapped[list["EvidenceRow"]] = relationship(cascade="all, delete-orphan")


class RCACandidateRow(Base):
    __tablename__ = "rca_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("rca_results.incident_id", ondelete="CASCADE"), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    service: Mapped[str] = mapped_column(String(128))
    score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    reason_codes: Mapped[list] = mapped_column(JSON)
    features: Mapped[dict] = mapped_column(JSON)


class EvidenceRow(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("rca_results.incident_id", ondelete="CASCADE"), index=True)
    evidence_id: Mapped[str] = mapped_column(String(16))
    type: Mapped[str] = mapped_column(String(16))
    service: Mapped[str] = mapped_column(String(128))
    summary: Mapped[str] = mapped_column(Text)
    timestamp: Mapped[float | None] = mapped_column(Float)
    value: Mapped[float | None] = mapped_column(Float)
    baseline: Mapped[float | None] = mapped_column(Float)


class InvestigationRow(Base):
    __tablename__ = "investigations"
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True)
    explanation: Mapped[str] = mapped_column(Text)
    llm_used: Mapped[bool] = mapped_column(Boolean)
    llm_model: Mapped[str | None] = mapped_column(String(64))
    grounding: Mapped[dict] = mapped_column(JSON)
    retrieved: Mapped[list] = mapped_column(JSON)
    steps_taken: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    incident: Mapped[IncidentRow] = relationship(back_populates="investigation")


class RecommendationRow(Base):
    __tablename__ = "recommendations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    action_id: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(128))
    risk_level: Mapped[str] = mapped_column(String(16))
    approval_required: Mapped[bool] = mapped_column(Boolean)
    steps: Mapped[list] = mapped_column(JSON)
    runbook_ref: Mapped[str | None] = mapped_column(String(64))
    rationale: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    incident: Mapped[IncidentRow] = relationship(back_populates="recommendations")
    approvals: Mapped[list["ApprovalRow"]] = relationship(cascade="all, delete-orphan")


class ApprovalRow(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recommendation_id: Mapped[str] = mapped_column(ForeignKey("recommendations.id", ondelete="CASCADE"), index=True)
    decision: Mapped[str] = mapped_column(String(16))
    reviewer: Mapped[str] = mapped_column(String(128))
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[float] = mapped_column(Float)


class UserRow(Base):
    """Dashboard account. Created with `python -m aiops.auth create-user`."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)   # stored lower-case
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(256))                    # scrypt, see aiops.auth.passwords
    role: Mapped[str] = mapped_column(String(16))                              # viewer | engineer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    last_login_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class AuthSessionRow(Base):
    """Server-side sign-in session. Only the SHA-256 of the cookie token is stored."""
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[float] = mapped_column(Float)
    last_seen_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    user: Mapped[UserRow] = relationship()


class AuditRow(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[float] = mapped_column(Float, default=time.time)
    incident_id: Mapped[str | None] = mapped_column(String(32), index=True)
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
