# Project documentation: project-wise incident management (Phase 15)

This document covers what Phase 15 added to the AI Incident Response system. The whole system
(pipeline, models, evaluation) is described in [PROJECT.md](../PROJECT.md); the live task log is
[IMPLEMENTATION.md](../IMPLEMENTATION.md).

Related Phase 15 documents:
[System architecture](SYSTEM_ARCHITECTURE.md) ·
[Database](DATABASE_DOCUMENTATION.md) ·
[API](API_DOCUMENTATION.md) ·
[Root cause analysis](ROOT_CAUSE_ANALYSIS.md) ·
[RAG and agentic AI](RAG_AND_AGENTIC_AI.md) ·
[Testing and bug report](TESTING_AND_BUG_REPORT.md) ·
[User manual](USER_MANUAL.md)

## 1. What changed

Before Phase 15 every incident lived in one global list. Phase 15 makes incidents belong to a project:

| Project kind | Has incidents? | Where incidents come from |
|---|---|---|
| Original project ("AI Incident Response Engineer") | yes | replaying any of the 736 recorded RCAEval cases (all nine variants) |
| Dataset-variant project (RE1-OB … RE3-TT) | yes | analysing that variant's own cases only |
| General project | no | none; the analysis sections are hidden |

Incidents of the original project are stored with `project_id = NULL` (they existed before projects
did) and are shown under the original project's id. Incidents of a variant project carry that
project's id and are visible only to its members.

## 2. Project workspace sections

The workspace navigation is grouped. General projects show only Overview, Data (datasets, files)
and Project (technology, progress, documentation, settings).

| Group | Section | What it shows |
|---|---|---|
| Overview | Overview | Description, facts, technology, and an incident summary (total, open, critical, awaiting approval, resolved) |
| Data | Datasets / Files & resources | Unchanged from Phase 13 |
| Data | Data processing | Variant: its cases, Analyse / Re-run per case, processing history. Original: the offline build description and the case replay form |
| Analysis | Anomaly detection | Anomaly events stored in this project's incidents, counts by detector, modality and severity, strongest first |
| Analysis | Incidents | Summary cards, search, filters, sort, paging, table, empty state |
| Analysis | Root cause analysis | Identified vs inconclusive counts, probable root-cause services, per-incident outcome and evidence gaps |
| Analysis | Dependency graph | Application topology with this project's incident overlay; the original project can switch application |
| Analysis | AI investigation | Every investigation of the project (explanation, grounding, recommendation) and a project-scoped knowledge search |
| Project | Reports | Markdown incident report rendered in the page; Markdown and CSV download |
| Project | Settings | Edit details, members and roles, delete (moved here from the header) |

## 3. Global incidents page

`/` (the Incidents menu entry) lists every incident the user may see across projects. Each row shows its
originating project and variant. Filters: project, dataset family, variant, severity, status, affected
service, detection date range, free-text search, and "include low-severity groups".

Low-severity groups (made only of `info` anomalies) are recorded but not investigated. They are hidden
by default (`min_severity=warning`) so the list is not flooded; the checkbox shows them. Summary cards
and the table always use the same filter, so their numbers agree.

## 4. Incident details

Route `/projects/{project}/incidents/{incident}` (the API checks the incident belongs to that project)
or `/incidents/{incident}` from the global list. The page uses the card layout of the original incident page. Three drop-downs (*Manage incident*, *Problem description*, *Incident lifecycle*) and smaller drop-downs inside the cards hold the Phase 15 detail, so the main view stays short. Content:

| | Section | Content and rules |
|---|---|---|
| A | Overview | Plain-language summary card, project, case, detection time, duration, services, alerts, owner, resolution note, status change, owner assignment |
| B | Problem description | **Observed** facts (each with anomaly ids) kept apart from **inferred** statements (each labelled with its source: RCA or dependency graph) |
| C | Anomaly evidence | Telemetry chart, every contributing anomaly (detector, signal, observed vs baseline, score, log line), detector configuration |
| D | Timeline | Two clocks: recording time (baseline, first anomaly, every anomaly, estimated onset) and processing time (audit log entries). Nothing is invented |
| E | Root cause | Conclusive result or an "RCA is inconclusive" banner, ranked candidates with reason codes, dependencies, supporting evidence by type, evidence gaps |
| F | Dependency graph | Case graph with the candidates and causal path |
| G | AI investigation | Explanation, grounding result, retrieved knowledge, steps, re-run button, history of earlier runs |
| H | Recommended resolution | Action, target, risk, why, expected impact, whether approval is needed, execution (dry run), approve/reject, propose another allowlisted action |
| I | Activity | Comments and the readable audit log; the evaluation-only "reveal injected fault" check |

Scores are always labelled as **relative scores**, not confidence: they are softmax-normalised among
the candidates of one incident and are not calibrated probabilities.

## 5. Lifecycle

```
Detected → Open → Investigating → Root cause identified → Awaiting approval → Remediating → Resolved → Closed
                                   ↘ (no approval needed) ────────────────────────────────↗
False positive, Reopened and Closed are reachable as listed in the transition table.
```

* Only the transitions in `aiops/incidents/lifecycle.py` are accepted; anything else is rejected with 409.
* Awaiting approval and Remediating are set only by the system: the pipeline (a recommendation that needs
  approval) and an approval decision (a non-read-only action). People cannot select them.
* Resolved, False positive, Reopened and Closed need a note of at least 5 characters from a person.
  Approval never resolves an incident.
* Closing an incident (resolved, false positive, closed) withdraws any recommendation still waiting for a
  decision; decisions on a closed incident are refused.
* Every change is an audit entry: who, when, from, to, note.

The full transition table is in [DATABASE_DOCUMENTATION.md](DATABASE_DOCUMENTATION.md#incident-status-values).

## 6. Incident creation and duplicates

Incidents are created only from anomalies the detectors found in a recorded case (no sample data).
Before a new incident is stored, `pipeline.find_duplicate` looks for one in the same scope (project),
same case, starting within ±60 s, with overlapping services. If found, nothing new is stored and the
existing incident gets a `duplicate_suppressed` audit entry.

## 7. Security and isolation

* Every incident route is on the protected `/api` router (sign-in required, CSRF and engineer role for writes).
* A variant project's incidents are visible only to its members; to anyone else the API answers
  404 "Incident not found." (it does not reveal that the incident exists).
* Opening an incident under the wrong project returns 404.
* Project viewers can read but not change incidents; original-project incidents can be changed by any engineer.
* Reports, project views, topology overlay and retrieval are scoped the same way.

## 8. Known limitations

* The 23 incidents written before the approval fix still show "Awaiting approval" without a pending
  approval. `python -m aiops.incidents repair-statuses` lists them; `--apply` corrects them (audited).
  It has not been run on the development database.
* Explanations stored before Phase 15 still say "confidence"; re-running the investigation regenerates them.
* The incident list has no separate "description" column; the title (computed from the RCA) is shown, and the
  full observed/inferred description is on the details page.
* Telemetry is replayed from recordings; actions are recorded as dry runs only.
