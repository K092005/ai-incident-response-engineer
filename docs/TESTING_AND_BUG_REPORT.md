# Testing and bug report: Phase 15 (project-wise incident management)

All results below were observed on the development laptop (Windows 11) on 2026-11-27, branch
`feature/project-incident-management`. Nothing here is estimated.

## 1. Automated tests

| Suite | Command | Result |
|---|---|---|
| System tests (API, pipeline, auth, projects, incidents) | `.venv/Scripts/python -m pytest tests -q` | **190 passed**, 0 failed, 0 skipped (93 s) |
| Data pipeline tests | `.venv/Scripts/python -m pytest dataset_pipeline/tests -q` | **27 passed** |
| Dashboard lint | `npm --prefix dashboard run lint` | no findings |
| Dashboard type check + build | `npm --prefix dashboard run build` (`tsc -b && vite build`) | success |

The system tests use a temporary SQLite database (`tests/conftest.py` sets `DATABASE_URL`), so they never
touch `artifacts/aiops.db`. They replay real RCAEval cases from the case store; nothing is mocked except
the forced failure in the failure test.

### `tests/test_incidents.py` (24 test functions, 30 test cases with parametrisation)

| Area | Tests |
|---|---|
| Creation and duplicates | `test_incidents_come_from_real_anomalies`, `test_replaying_a_case_again_creates_no_duplicates`, `test_low_risk_recommendation_does_not_claim_to_await_approval` |
| Lists, filters, isolation | `test_global_list_shows_project_identity_and_filters`, `test_project_lists_and_stats_are_isolated`, `test_empty_project_has_no_incidents`, `test_general_project_has_no_incident_pipeline`, `test_invalid_ids_and_filters` (parametrised) |
| Authorisation | `test_outsider_cannot_see_or_change_project_incidents`, `test_incident_opened_under_the_wrong_project_is_not_found`, `test_project_viewer_reads_but_cannot_change` |
| Lifecycle and approval | `test_status_transitions_are_validated`, `test_approval_does_not_resolve_and_resolution_needs_a_human`, `test_closing_an_incident_withdraws_open_recommendations`, `test_repair_moves_only_stale_awaiting_approval_rows` |
| Collaboration | `test_comments_owner_and_persistence`, `test_engineer_proposal_goes_through_the_safety_gate` |
| RCA | `test_rca_view_and_missing_modalities`, `test_inconclusive_rca_keeps_the_incident_investigating` |
| Investigation | `test_investigation_uses_project_scoped_retrieval_and_keeps_history`, `test_investigation_failure_keeps_previous_result` |
| Views, reports, topology, deletion | `test_project_views_and_reports_are_scoped`, `test_original_project_topology_and_legacy_status`, `test_purging_a_project_removes_its_incidents` |

Existing tests that were changed: `tests/test_security.py` imports `DecisionIn` from its new module, and
`tests/test_variant_projects.py` asks for `project_id=original` explicitly, because the list without a
project is now global. The route-protection test still enumerates every route and passes.

## 2. Checks in the running application

API + built dashboard on `http://localhost:8000`, signed in as the local test engineer account.
Screenshots are in [screenshots/](screenshots/).

| Check | Observed |
|---|---|
| Global incidents list | 54 incidents with warning or critical severity (97 including low-severity groups); each row shows its project or variant; the project filter lists the original project and the nine variant projects |
| Project incidents (RE3-TT) | Cards and table show only RE3-TT incidents (5 warning/critical of 9) |
| Incident details, all 9 sections | Rendered for `INC-266b6b1473` with real anomalies, a two-clock timeline, RCA with an evidence gap, graph, investigation and activity |
| Re-run investigation | Took about 16 s. Previous result kept as `investigation_superseded`, old recommendation `superseded`, status went Awaiting approval → Investigating → Root cause identified (read-only action, no approval needed), new text says "relative score" |
| Status change | Root cause identified → Resolved with a note; toast shown; note displayed; timeline entry added |
| Workspace sections | Data processing (original + variant), Anomaly detection (143 events), Root cause analysis, Dependency graph, AI investigation, Reports (rendered Markdown, downloads) |
| Narrow window (phone width) | Tabs wrap, no horizontal page scroll |

These checks changed real data in the development database: `INC-266b6b1473` was re-investigated
and then resolved with the note "E2E check: …". Its earlier `investigate_network` recommendation stayed
`proposed`, because it was resolved before fix F8 below. The page now shows "No decision is possible
while the incident is closed".

## 3. Bugs found and fixed (self-review)

Each item was found by reviewing my own change, by a test, or by using the running app.

| # | Problem | How it was found | Fix | Test |
|---|---|---|---|---|
| F1 | Deleting a project permanently left its incidents orphaned | code review of `purge_project` | delete the project's incidents (cascade) first; count in audit | `test_purging_a_project_removes_its_incidents` |
| F2 | Replaying a case again created duplicate incidents | review of `process_case` | `find_duplicate` (scope, case, ±60 s, overlapping services) + `duplicate_suppressed` audit | `test_replaying_a_case_again_creates_no_duplicates` |
| F3 | Every investigated incident was set to Awaiting approval, even for low-risk read-only actions | review of the pipeline | only when the recommendation needs approval | `test_low_risk_recommendation_does_not_claim_to_await_approval` |
| F4 | Old status values (RCA_READY, APPROVED, …) do not exist in the new lifecycle | review | mapped on read, never rewritten | `test_original_project_topology_and_legacy_status` |
| F5 | Softmax scores were called "confidence" (UI summary card and template explainer) | review + seen in the running app | "relative score … not a calibrated probability" everywhere | (UI + wording) |
| F6 | The list without `project_id` returned only original incidents, so it could not be the global list | review | global by default, `project_id=original` for the original project | `test_global_list_shows_project_identity_and_filters` |
| F7 | Approving a read-only diagnostic moved the incident to Remediating | review | only non-read-only actions do | `test_approval_does_not_resolve_and_resolution_needs_a_human` |
| F8 | A resolved incident kept an approvable recommendation (Approve buttons on a resolved incident) | running app | closing withdraws open recommendations; decisions on closed incidents → 409; UI hides the buttons. **My first fix compared the previous status instead of the new one; the new test caught it** | `test_closing_an_incident_withdraws_open_recommendations` |
| F9 | Original project graph said "0 calls observed, no traces" for Online Boutique | running app | edges that are both documented and observed (`both`) are now counted | assertion in `test_original_project_topology_and_legacy_status` |
| F10 | Original-project incidents returned `project_id: null`, so breadcrumbs could not link to the project | browser check | the summary keeps the original project's id | same test |
| F11 | Project dependency graph was a flat line (one gateway calling ~40 services) | screenshot | force-directed layout for whole-application graphs | visual |
| F12 | Grouped workspace tabs scrolled sideways and hid the active tab | screenshot | groups wrap | visual (desktop + phone width) |
| F13 | Global table was wider than the page ("View details" cut off) | screenshot | project shown under the title instead of in its own column | visual |
| F14 | My new index migration failed on an old-schema table (index on a column that is never added) | existing test `test_additive_migration_keeps_existing_rows` | create an index only when its columns exist | that test |

## 4. Known issues (not fixed)

| Issue | Why not fixed | What to do |
|---|---|---|
| 23 incidents in the development database show "Awaiting approval" without a pending approval (written before F3) | Changing stored data needs your decision | `python -m aiops.incidents repair-statuses` lists them (dry run, verified: 23); add `--apply` to correct them with audit entries |
| Explanations stored before F5 still say "confidence" | Stored records are not rewritten | re-run the investigation |
| No separate "description" column in incident tables | Description is computed per incident; the details page shows it in full | could add a one-line summary if wanted |
| General-project behaviour checked by tests only | No general project exists in the development database and I did not create one there | — |
| LLM explanations untested end to end | No API key on this machine | — |
