# Root cause analysis in incident management (Phase 15)

How the RCA engine ranks candidates is documented in [ALGORITHMS.md](../ALGORITHMS.md) and measured
in [EVALUATION_RESULTS.md](../EVALUATION_RESULTS.md). This page describes how Phase 15 presents an
RCA result for one incident and for a project, and the rules that stop it from overstating.

## Where it comes from

`pipeline.investigate_and_persist` runs `run_rca` on the incident's anomalies and the recorded case,
stores `rca_results`, `rca_candidates` and `evidence`, and writes `rca_completed` to the audit log.
The RCA is deterministic; the language model (when configured) only explains it and never chooses the
root cause.

## Conclusive or not

`views.rca_view` (`GET /api/incidents/{id}/rca`) marks a result **conclusive** only when:

* the RCA status is `completed` (not `ambiguous` or `insufficient_evidence`), and
* there is a top-ranked candidate.

Otherwise the page shows the banner **"RCA is inconclusive: treat the candidates below as hypotheses,
not a finding."**. No probable root cause is named, and the incident stays in *Investigating* instead
of moving to *Root cause identified*. The incident title follows the same rule: "Inconclusive:
anomalies in …" instead of "Packet loss in X".

| Incident list value (`root_cause_status`) | Meaning |
|---|---|
| identified | conclusive RCA |
| ambiguous | RCA completed but the ranking is ambiguous |
| inconclusive | insufficient evidence |
| not investigated | no RCA stored (e.g. low-severity groups) |

## Scores, not confidence

Candidate scores are softmax-normalised among the candidates of one incident. They sum to 100 % for
that incident and say how a candidate compares with the others. They are **not calibrated
probabilities**, so every page labels them "relative score" and shows the note:

> Scores are softmax-normalised relative scores among the candidates, not calibrated probabilities.

The fault-type value is the classifier's score, also uncalibrated. The template explainer was changed
in Phase 15 to say "relative score … not a calibrated probability" and "classifier score …,
uncalibrated" instead of "confidence". Explanations stored earlier keep their old wording until the
investigation is re-run.

## What the RCA section shows

| Part | Source |
|---|---|
| Ranked candidates with reason codes (e.g. *earliest onset*, *likely victim latency only*) | `rca_candidates` |
| Dependencies of the top candidate (who calls it, what it calls) | application dependency graph (`aiops/topology/graph.py`) |
| Causal path | RCA result |
| Supporting evidence grouped by metric / log / trace / topology, with ids (E1, E2, …) | `evidence` |
| Evidence gaps and uncertainty | RCA `evidence_limitations`, telemetry missing for the dataset (e.g. RE1 has metrics only), and a warning when the second candidate scores at least half of the first |

## Project view

`GET /api/projects/{pid}/incident-views/rca` and the *Root cause analysis* section list each analysed
incident of the project with its outcome, top candidate, fault type and evidence gaps, plus counts of
probable root-cause services and RCA outcomes. Only conclusive results are counted as root causes.

## Example (real record, development database)

Incident `INC-266b6b1473`, project RE3-TT, case `RE3-TT__ts-route-service_f1__2`:

* Top candidate `ts-payment-service`, relative score 46 %; second `ts-preserve-service`, 27 %.
* Evidence gap shown: "the second candidate (ts-preserve-service) scores close to the first".
* The ground truth (`GET /api/cases/RE3-TT__ts-route-service_f1__2/ground_truth`, test split) is
  `ts-route-service` with fault type `UNDOCUMENTED_F1`. The top candidate is therefore **wrong** for
  this incident, and the title's "Packet loss" is only the fault classifier's guess for an RE3 fault
  type that the benchmark does not document. That is why the page keeps candidates, scores and gaps visible, and why a
  person must confirm before anything is resolved.
