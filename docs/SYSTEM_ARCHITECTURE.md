# System architecture: incident management (Phase 15)

The overall pipeline (detection → correlation → RCA → retrieval → agent → approval) is described in
[PROJECT.md](../PROJECT.md). This page shows where Phase 15 code sits and how a request flows.

## Modules

| Layer | Module | Responsibility |
|---|---|---|
| Lifecycle | `aiops/incidents/lifecycle.py` | Status names, legacy mapping, transition table, `change()` (validates, timestamps, audits) |
| Read side | `aiops/incidents/views.py` | `Scope` (which incidents a request may see), list/filter/sort/paging, stats, titles, observed vs inferred description, two-clock timeline, RCA view, detection configuration, project views |
| Write side | `aiops/incidents/service.py` | Status change (withdraws open recommendations on close), comments, owner, engineer-proposed actions (safety gate), re-investigation |
| Reports | `aiops/incidents/report.py` | Markdown report and CSV export from stored records |
| Maintenance | `aiops/incidents/__main__.py` | `repair-statuses` (dry run by default) |
| API | `aiops/api/incidents.py` | All incident routes; included in the single protected `/api` router in `aiops/api/main.py` |
| Pipeline | `aiops/service/pipeline.py` | Creates incidents from real anomalies, duplicate check, RCA + agent, status changes via `lifecycle.change(system=True)`, approval decision |
| Projects | `aiops/projects/service.py`, `analysis.py`, `aiops/api/projects.py` | Membership/roles (`access`), purge deletes the project's incidents, topology with incident overlay |
| UI | `dashboard/src/components/IncidentList.tsx`, `pages/IncidentDetail.tsx`, `pages/projects/IncidentSections.tsx`, `AnalysisTab.tsx`, `ProjectWorkspace.tsx`, `components/ReplayCase.tsx` | Lists, details, workspace sections |

## Request flow: reading a project's incidents

```
Browser ── GET /api/incidents?project_id=PRJ-… ──▶ current_user (session cookie)
                                                   │
                                                   ▼
                                         views.Scope(s, user, project_id)
                                           • "original"   → project_id IS NULL
                                           • PRJ (variant) → projects.service.access() → 404 if not a member
                                           • PRJ (general) → 409 (no incident pipeline)
                                           • none          → NULL OR member projects
                                                   │
                                         views.list_incidents(scope, filters) → page + X-Total-Count
```

## Request flow: changing an incident

```
POST /api/incidents/{id}/status  (engineer role + X-CSRF-Token)
  → views.incident_for(need="edit")        404 for non-members, 403 for project viewers
  → service.set_status → lifecycle.change  409 for an invalid move or a missing note
  → audit_log row (from, to, note, by)
  → on a closed state: open recommendations → "withdrawn" + audit row
```

## Incident creation

```
case replay / project analysis
  → detection (iforest, lstm_ae, zscore, logs, traces) → correlation into incidents
  → find_duplicate(scope, case, ±60 s, overlapping services) ── yes ─▶ audit duplicate_suppressed, stop
  → open_incident (status OPEN, project_id)            ── no
  → RCA → INVESTIGATING → ROOT_CAUSE_IDENTIFIED (only when the RCA completed with a top candidate)
  → agent (project-scoped retrieval) → recommendation
  → AWAITING_APPROVAL only if the recommendation needs approval
```

## Design decisions (and why)

| Decision | Why | Alternative rejected |
|---|---|---|
| Audit log is the only history | One source of truth for timeline, activity and reports | A second history table would drift from the audit log |
| Titles and descriptions computed on read | Always match the stored RCA; no stale text | Storing text at creation would go stale after re-investigation |
| Original incidents keep `project_id = NULL` | Existing rows stay valid; no data migration | Back-filling the original project id would rewrite 30+ rows |
| Legacy statuses mapped on read | Old rows are not rewritten silently | A bulk rename would hide what the old code stored |
| Two clocks in the timeline | Recording time and processing time are years apart; mixing them would mislead | One merged list |
| No "high" severity | The severity rules define critical, warning and info only | Inventing a level for the requested "high" card |
| Lazy imports of analysis libraries | The API keeps serving incidents when Smart App Control blocks a native wheel | Hard imports would take the whole API down |
