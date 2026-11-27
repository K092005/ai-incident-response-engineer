# Database documentation: incidents (Phase 15)

Schema source of truth: `aiops/db/models.py` (SQLAlchemy 2). SQLite by default
(`artifacts/aiops.db`), MySQL through `DATABASE_URL`. The listing below was produced from the
models with `Base.metadata` on 2026-11-27.

## Incident tables and relations

```
projects 1 ──< incidents (project_id, ON DELETE CASCADE, NULL = original project)
incidents 1 ──< anomaly_events (incident_id)
incidents 1 ── 1 rca_results (incident_id) 1 ──< rca_candidates, evidence
incidents 1 ── 1 investigations (incident_id)
incidents 1 ──< recommendations (incident_id) 1 ──< approvals (recommendation_id)
audit_log.incident_id → incidents.id (indexed, no FK: audit rows outlive what they describe)
```

| Table | Columns (FK →) | Indexes |
|---|---|---|
| incidents | id (PK), case_id, source_dataset, application, start_time, end_time, estimated_onset, severity, status, affected_services (JSON), n_raw_alerts, n_events, thread_id, created_at, **project_id → projects.id**, **owner**, **updated_at**, **resolved_at**, **resolution_note** | case_id, status, project_id, **start_time** |
| anomaly_events | id, incident_id → incidents.id, timestamp, service, signal_type, detector, metric_name, observed_value, baseline_value, deviation, score, severity, count, log_snippets | incident_id |
| rca_results | incident_id (PK, → incidents.id), method, status, anomaly_time, confidence, causal_path, affected_services, evidence_limitations, predicted_fault_type, fault_type_confidence | PK |
| rca_candidates | id, incident_id → rca_results.incident_id, rank, service, score, confidence, reason_codes, features | incident_id |
| evidence | id, incident_id → rca_results.incident_id, evidence_id, type, service, summary, timestamp, value, baseline | incident_id |
| investigations | incident_id (PK, → incidents.id), explanation, llm_used, llm_model, grounding, retrieved, steps_taken, created_at | PK |
| recommendations | id, incident_id → incidents.id, action_id, target, risk_level, approval_required, steps, runbook_ref, rationale, status | incident_id |
| approvals | id, recommendation_id → recommendations.id, decision, reviewer, comment, decided_at | recommendation_id |
| audit_log | id, ts, incident_id, actor, action, detail (JSON) | incident_id |

Bold = added in Phase 15. All new columns are nullable, so existing databases keep every row.

## Migration

`create_all()` never alters existing tables. `aiops/db/session.py::_add_missing_columns` runs at
start-up and is additive only:

1. adds nullable columns that a model declares but the table lacks (`ALTER TABLE … ADD COLUMN`), with their index;
2. (Phase 15) creates indexes declared later on columns that already existed (`incidents.start_time`).

Nothing is dropped, renamed or rewritten. It was checked on a copy of the development database: the
index is created and a second run changes nothing.

## Incident status values

Stored in `incidents.status` (upper case). Rows from before Phase 15 may hold legacy values; they are
mapped when read and never rewritten: `RCA_READY` → Root cause identified, `APPROVED` → Remediating,
`REJECTED` → Root cause identified, `FAILED` → Open.

| From | Allowed next |
|---|---|
| DETECTED | OPEN, FALSE_POSITIVE |
| OPEN | INVESTIGATING, FALSE_POSITIVE, CLOSED |
| INVESTIGATING | ROOT_CAUSE_IDENTIFIED, AWAITING_APPROVAL\*, OPEN, FALSE_POSITIVE |
| ROOT_CAUSE_IDENTIFIED | AWAITING_APPROVAL\*, REMEDIATING\*, INVESTIGATING, RESOLVED†, FALSE_POSITIVE† |
| AWAITING_APPROVAL | REMEDIATING\*, ROOT_CAUSE_IDENTIFIED, INVESTIGATING |
| REMEDIATING | RESOLVED†, INVESTIGATING |
| RESOLVED | CLOSED†, REOPENED† |
| FALSE_POSITIVE | REOPENED†, CLOSED† |
| REOPENED | INVESTIGATING, FALSE_POSITIVE† |
| CLOSED | REOPENED† |

\* system only (pipeline or approval decision) · † needs a note of at least 5 characters.

## Recommendation status values

`proposed` (no approval needed), `awaiting_approval`, `dry_run_executed` (approved), `rejected`,
`superseded` (replaced by a re-investigation or a newer proposal), `withdrawn` (the incident was closed
before a decision).

## Audit actions written for incidents

`incident_opened`, `rca_completed`, `recommendation_proposed`, `recommendation_approved`,
`recommendation_rejected`, `dry_run_execution`, `status_changed`, `comment`, `owner_changed`,
`investigation_started`, `investigation_superseded` (keeps a snapshot of the previous result),
`investigation_failed`, `duplicate_suppressed`, `recommendation_withdrawn`.

## Deleting a project

Moving a project to the trash hides it and its incidents from everyone. Permanently deleting it
(`purge_project`) deletes its incidents with all child rows (ORM cascade) before the project, and
records the incident count in the `project_purged` audit entry. The original project cannot be deleted.
