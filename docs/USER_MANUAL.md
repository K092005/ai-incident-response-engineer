# User manual: incidents (Phase 15)

How to run the system is in [MANUAL_RUN_GUIDE.md](../MANUAL_RUN_GUIDE.md). Accounts are created by an
administrator (`python -m aiops.auth create-user …`); there is no self-registration. All screenshots
come from the running application on the development laptop (dark theme).

## Roles

| Account role | Project role | Can |
|---|---|---|
| viewer | any | read incidents of projects they belong to and of the original project |
| engineer | viewer | read |
| engineer | editor / owner | change status, comment, assign owner, propose actions, approve/reject, re-investigate, analyse cases |
| engineer | not a member | nothing in that project (it is not found) |

Original-project incidents can be changed by any engineer.

## 1. Find incidents

**All projects**: menu *Incidents*. Each row shows the project or variant it came from.

![Global incidents](screenshots/p15-01-global-incidents.jpg)

* Cards: total, open, critical, warning, investigating, awaiting approval, resolved or closed.
  There is no "high" card because the severity rules have only critical, warning and info.
* Filters: search, project, family, variant, severity, status, affected service, date range, sort.
* *Include low-severity groups* also shows incidents made only of low-severity anomalies (they are not investigated).

**One project**: *Projects* → open a project → *Analysis* → *Incidents*. Only that project's incidents
are shown; the server enforces this.

![Project incidents](screenshots/p15-02-project-incidents.jpg)

## 2. Create incidents

* **Dataset-variant project**: *Data* → *Data processing* → *Analyse* on a case. Running a case again does
  not duplicate incidents that already exist.
* **Original project**: *Data processing* → *Replay a recorded case* (or the collapsible form under the
  global list).

![Original project data processing](screenshots/p15-10-original-processing.jpg)

## 3. Work on an incident

Open an incident with *View details*. The links at the top jump to each section.

![Incident overview](screenshots/p15-03-incident-overview.jpg)

1. **Read the summary.** *What went wrong* gives the probable cause with its relative score (not a
   probability), the next step and the status.
2. **Check the evidence.** *Problem description* separates what the telemetry shows (with anomaly ids)
   from what the analysis infers.
   ![Problem description](screenshots/p15-04-problem-description.jpg)
3. **Follow the timeline.** On the left, recording time: baseline, first anomaly, estimated onset. On the
   right, what the system and people did, and when.
   ![Timeline](screenshots/p15-05-incident-timeline.jpg)
4. **Judge the root cause.** If the RCA is inconclusive a yellow banner says so and no root cause is named.
   Look at the alternatives and the *evidence gaps*.
   ![Root cause analysis](screenshots/p15-06-incident-rca.jpg)
5. **Investigate.** *AI investigation* → *Re-run investigation* runs RCA and the agent again with this
   project's knowledge only. The previous result is kept in the history.
6. **Decide on the action.** *Recommended resolution* shows the action, risk, expected impact and whether
   approval is needed. *Approve* records a **dry run**: nothing is executed. Use *Propose a different
   action* for another allowlisted action.
7. **Change the status.** In *Incident overview* → *Change status*, the list offers only the allowed next
   statuses. Resolved, False positive, Reopened and Closed need a note. *Awaiting approval* and
   *Remediating* are set by the approval workflow, not by hand. Resolving withdraws any recommendation still
   waiting for a decision.
8. **Collaborate.** Assign an owner (must be a project member) and add comments in *Activity*.

## 4. Project analysis sections

| Section | Use it to |
|---|---|
| Anomaly detection | see which detectors and modalities produced the anomalies, strongest first |
| Root cause analysis | compare outcomes across incidents |
| Dependency graph | see where incidents cluster (red = most frequent probable root cause) |
| AI investigation | review every explanation and recommendation; search the project's knowledge |
| Reports | read the incident report, download Markdown or CSV |

![Project RCA](screenshots/p15-07-project-rca.jpg)
![Dependency graph](screenshots/p15-08-project-graph.jpg)
![Report](screenshots/p15-09-project-report.jpg)

## 5. Messages you may see

| Message | Meaning |
|---|---|
| "Incident not found." | it does not exist, or it belongs to a project you are not a member of |
| "Cannot change status from X to Y. Allowed next: …" | not a valid lifecycle move |
| "… needs a note (at least 5 characters)." | write what was done or why |
| "No decision is possible while the incident is closed; reopen it first." | the incident was resolved or closed before the recommendation was decided |
| "The investigation failed; the previous result was kept." | the RCA or agent raised an error; it is in the activity log |

## 6. Maintenance (administrator)

```powershell
.venv/Scripts/python -m aiops.incidents repair-statuses
```

This lists incidents stored as *Awaiting approval* although no approval is pending (written before
Phase 15). Add `--apply` to move them to *Root cause identified* or *Investigating*; each change is
audit-logged as `system-repair`.
