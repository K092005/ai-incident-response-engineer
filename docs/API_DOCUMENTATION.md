# API documentation: incidents (Phase 15)

All routes are under `/api` and need a signed-in session (cookie `aiops_session`). State-changing
routes (POST) also need the engineer role and the `X-CSRF-Token` header. Errors are JSON
`{"detail": "…"}`. Code: `aiops/api/incidents.py`; response shapes match `dashboard/src/types.ts`.

## Scope and authorisation

| Parameter | Meaning |
|---|---|
| no `project_id` | every incident the user may see: original-project incidents plus those of projects the user is a member of |
| `project_id=original` or the original project's `PRJ-…` id | original-project incidents only |
| `project_id=PRJ-…` (dataset variant) | that project only; **404** if the user is not a member |
| `project_id=PRJ-…` (general project) | **409**: general projects have no incident pipeline |

Single-incident routes return **404 "Incident not found."** to non-members, and **404** when the
`project_id` context does not match the incident. Writes return **403** for project viewers (variant
projects) and for viewer accounts.

## Lists

### `GET /incidents`
Query: `project_id`, `family` (`RE1`…), `variant` (`RE2-TT`…), `severity` (`critical|warning|info`),
`min_severity` (`warning` hides info-only groups), `status` (canonical name; legacy values included),
`service`, `date_from`, `date_to` (ISO dates, detection time), `q` (search in id, title, case, services),
`case_id`, `open_only`, `sort` (`detected|created|updated|severity|status`), `order` (`asc|desc`),
`limit` (1–1000, default 200), `offset`.
Returns a list of summaries; total count in the `X-Total-Count` header. Summary fields: `id, title,
case_id, application, source_dataset, project_id, project_name, project_kind, dataset_family,
dataset_variant, start_time, end_time, estimated_onset, severity, status, status_label,
affected_services, n_raw_alerts, n_events, created_at, updated_at, owner, top_candidate,
rca_status, root_cause_status, predicted_fault_type, fault_type_confidence, recommendation`.

### `GET /incidents/stats`
Same filters. Returns `total, open, critical, warning, info, investigating, awaiting_approval, resolved, services`.

## One incident

| Route | Returns |
|---|---|
| `GET /incidents/{id}?project_id=` | Full detail: summary fields plus `events, rca, investigation, recommendations` (with `expected_impact, read_only, execution, approvals`), `audit, description {observed, inferred, modalities}, allowed_transitions, can_investigate, resolution_note, resolved_at, available_actions, services` |
| `GET /incidents/{id}/lifecycle` | `telemetry[]` (recording-time events), `processing[]` (audit entries), `status, resolved, resolution_note` |
| `GET /incidents/{id}/anomalies` | Contributing anomaly events and `detection` (detector parameters, trigger detectors, severity rules) |
| `GET /incidents/{id}/rca` | `conclusive, message, method, probable_root_cause, score_note, top, alternatives, fault_type_label, fault_type_score, causal_path, dependencies, evidence (by type), evidence_gaps, missing_modalities` |
| `GET /incidents/{id}/investigations` | `current` investigation and `history` (audit entries of earlier runs) |
| `GET /incidents/{id}/timeline` | Telemetry series for the chart |
| `GET /incidents/{id}/graph` | Case dependency graph with candidates and causal path |

## Changes

| Route | Body | Result / errors |
|---|---|---|
| `POST /incidents/{id}/status` | `{status, note}` (note ≤ 4000) | `{from, status, allowed_transitions}`; **409** invalid transition, system-only target, or note under 5 characters where required. Closing withdraws open recommendations |
| `POST /incidents/{id}/comments` | `{text}` (1–4000) | 201 |
| `POST /incidents/{id}/owner` | `{email}` or `{email: null}` | **404** no active account with that e-mail; **422** the account is not a member of the incident's project |
| `POST /incidents/{id}/recommendations` | `{action_id, target, rationale}` | 201 recommendation; **422** if the action is not allowlisted or the safety gate refuses it; **409** if the incident is closed; older open recommendations become `superseded` |
| `POST /incidents/{id}/investigate` | none | Re-runs detection, RCA and the agent with project-scoped retrieval; **409** when the status does not allow it; **502** on failure (previous result kept, `investigation_failed` audited) |
| `POST /recommendations/{id}/decision` | `{decision: approve|reject, comment}` | Reviewer = signed-in user. Approve records a dry run; a non-read-only action moves the incident to Remediating. **409** if already decided or the incident is closed |

## Project views

| Route | Returns |
|---|---|
| `GET /projects/{pid}/incident-views/anomalies` | `total, by_detector, by_modality, by_severity, items[]` |
| `GET /projects/{pid}/incident-views/rca` | `total, by_status, root_cause_services, items[]` |
| `GET /projects/{pid}/incident-views/investigations` | one entry per investigated incident |
| `GET /projects/{pid}/report?format=md|csv` | Markdown report or CSV export (attachment) |
| `GET /projects/{pid}/topology?application=` | Topology with incident overlay (`root_cause_count`, `affected_count` per node, `incidents`); `application` applies to the original project |

## Example

```bash
curl -b cookies.txt "http://localhost:8000/api/incidents?project_id=PRJ-2ba816485a&min_severity=warning&sort=severity&limit=25" -i
curl -b cookies.txt -H "X-CSRF-Token: $CSRF" -H "Content-Type: application/json" \
     -d '{"status":"RESOLVED","note":"Latency back to baseline after the fault window."}' \
     http://localhost:8000/api/incidents/INC-266b6b1473/status
```
