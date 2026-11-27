"""P7.1 Relational schema (SQLAlchemy 2.0). Works on MySQL 8 and SQLite.

incidents 1-* anomaly_events
incidents 1-1 rca_results 1-* rca_candidates, 1-* evidence
incidents 1-1 investigations
incidents 1-* recommendations 1-* approvals
audit_log: every state transition, decision, dry-run execution and sign-in
users 1-* auth_sessions
projects 1-* project_members, project_categories, project_files, project_technologies,
             project_tasks, project_docs 1-* project_doc_revisions
"""
from __future__ import annotations

import time

from sqlalchemy import JSON, BigInteger, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


LongText = Text().with_variant(LONGTEXT(), "mysql")   # MySQL TEXT stops at 64 kB


class IncidentRow(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str | None] = mapped_column(String(128), index=True)
    source_dataset: Mapped[str | None] = mapped_column(String(16))
    application: Mapped[str] = mapped_column(String(64))
    start_time: Mapped[float] = mapped_column(Float, index=True)       # default sort + date filter (P15)
    end_time: Mapped[float] = mapped_column(Float)
    estimated_onset: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), index=True)
    affected_services: Mapped[list] = mapped_column(JSON)
    n_raw_alerts: Mapped[int] = mapped_column(Integer)
    n_events: Mapped[int] = mapped_column(Integer)
    thread_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    # P14: NULL = the original AI Incident Response project; otherwise the dataset-variant
    # project (projects.id) whose analysis produced this incident. Queries are always scoped by it.
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    # P15 lifecycle (status values: aiops/incidents/lifecycle.py). NULL on rows created before P15.
    owner: Mapped[str | None] = mapped_column(String(254), nullable=True)
    updated_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolved_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)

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


# ------------------------------------------------------------------ projects workspace (P13)
class ProjectRow(Base):
    """A project in the Projects workspace. Soft-deleted rows (deleted_at set) are in the trash."""
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # PRJ-…
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)  # lower(name); NULL in trash
    description: Mapped[str] = mapped_column(Text)
    objective: Mapped[str] = mapped_column(Text, default="")
    scope: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    start_date: Mapped[str] = mapped_column(String(10))                        # YYYY-MM-DD
    end_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    image_mime: Mapped[str | None] = mapped_column(String(32), nullable=True)  # cover image stored on disk
    # P14: general (user-created) | original (the AI Incident Response system itself) | dataset_variant
    kind: Mapped[str] = mapped_column(String(24), default="general", index=True)
    dataset_family: Mapped[str | None] = mapped_column(String(16), nullable=True)       # RE1 | RE2 | RE3
    dataset_variant: Mapped[str | None] = mapped_column(String(16), nullable=True, unique=True)  # RE1-OB, ...
    application: Mapped[str | None] = mapped_column(String(64), nullable=True)
    modalities: Mapped[list] = mapped_column(JSON, default=list)                        # metrics/logs/traces
    processing_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    dataset_stats: Mapped[dict] = mapped_column(JSON, default=dict)                     # counts, archive, time range
    created_by: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    members: Mapped[list["ProjectMemberRow"]] = relationship(cascade="all, delete-orphan")
    categories: Mapped[list["ProjectCategoryRow"]] = relationship(cascade="all, delete-orphan")
    files: Mapped[list["ProjectFileRow"]] = relationship(cascade="all, delete-orphan")
    technologies: Mapped[list["ProjectTechnologyRow"]] = relationship(cascade="all, delete-orphan")
    tasks: Mapped[list["ProjectTaskRow"]] = relationship(cascade="all, delete-orphan")
    docs: Mapped[list["ProjectDocRow"]] = relationship(cascade="all, delete-orphan")


class ProjectMemberRow(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))                              # owner | editor | viewer
    added_at: Mapped[float] = mapped_column(Float, default=time.time)
    user: Mapped[UserRow] = relationship()


class ProjectCategoryRow(Base):
    """User-defined dataset category of one project (for example: Combined metrics)."""
    __tablename__ = "project_categories"
    __table_args__ = (UniqueConstraint("project_id", "name_key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # CAT-…
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    name_key: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class ProjectFileRow(Base):
    """A dataset, a resource file or a link/code reference of one project.
    Uploaded content lives at artifacts/projects/<project_id>/files/<id>; the
    uploaded file name is only metadata and never part of a path."""
    __tablename__ = "project_files"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # FIL-…
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)                  # dataset | resource | link
    category_id: Mapped[str | None] = mapped_column(ForeignKey("project_categories.id", ondelete="SET NULL"), nullable=True)
    resource_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    display_name: Mapped[str] = mapped_column(String(160))
    ext: Mapped[str] = mapped_column(String(16), default="")
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)        # links / code references
    description: Mapped[str] = mapped_column(Text, default="")
    labels: Mapped[list] = mapped_column(JSON, default=list)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)                  # columns, row count, … (see storage.py)
    version: Mapped[int] = mapped_column(Integer, default=1)
    uploaded_by: Mapped[str] = mapped_column(String(254))
    uploaded_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class ProjectTechnologyRow(Base):
    __tablename__ = "project_technologies"
    __table_args__ = (UniqueConstraint("project_id", "name_key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # TEC-…
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    name_key: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(40), default="Other")
    version: Mapped[str] = mapped_column(String(40), default="")
    purpose: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class ProjectTaskRow(Base):
    __tablename__ = "project_tasks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # TSK-…
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="task")              # task | milestone
    priority: Mapped[str] = mapped_column(String(16), default="medium")        # low | medium | high | critical
    status: Mapped[str] = mapped_column(String(16), default="pending")         # pending | in_progress | completed
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_by: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class ProjectDocRow(Base):
    """Markdown document of a project. `version` increases on every save (optimistic locking)."""
    __tablename__ = "project_docs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # DOC-…
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(LongText, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_by: Mapped[str] = mapped_column(String(254))
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revisions: Mapped[list["ProjectDocRevisionRow"]] = relationship(cascade="all, delete-orphan",
                                                                    order_by="ProjectDocRevisionRow.version")


class ProjectDocRevisionRow(Base):
    """Earlier versions of a document (the newest REVISIONS_KEPT are kept)."""
    __tablename__ = "project_doc_revisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # REV-…
    doc_id: Mapped[str] = mapped_column(ForeignKey("project_docs.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(LongText)
    saved_by: Mapped[str] = mapped_column(String(254))
    saved_at: Mapped[float] = mapped_column(Float)
