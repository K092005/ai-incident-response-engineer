# Combination Report: which sources were combined, and how

## The rule applied

All 9 sources share one canonical schema (`config/schema_mappings.yaml`)
and one case-identity scheme (`combined_case_id = source__case_folder__trial`),
so all 9 **are** combined into the single `data/combined/` dataset - but as
a **multi-table, source-tagged** dataset, never as one undifferentiated
table: every row in every combined file carries `source_dataset` and
`combined_case_id`, and no row-level cross-source join is ever performed
(there is nothing valid to join across sources on - different trials,
different applications, different timestamps/epochs).

Nothing was excluded from combination for incompatibility reasons - the 9
archives are different generations/apps of the *same* benchmark family with
a genuinely common structure (case folder -> trial -> metrics/logs/traces +
inject_time.txt). The differences between them (modality availability,
fault vocabulary, trial counts) are handled as documented, per-row
variation (`has_logs`/`has_traces`/`fault_type` columns), not as a reason to
keep them in separate, unmerged datasets.

## What never gets merged across sources

- **Applications are never cross-mapped.** `adservice` (online-boutique)
  and `carts` (sock-shop) are never treated as "the same service" just
  because both are metric columns - the dependency graph, feature
  pivoting and validation (`tests/test_combined_dataset.py`) are all keyed
  by `application`, so a service name is only ever compared against its own
  app's canonical service list (`config/schema_mappings.yaml`).
- **Fault semantics are never equated across generations.** RE1/RE2's
  `cpu/mem/disk/delay/loss/socket` codes get a readable `fault_type` because
  they are standard, unambiguous stressor names. RE3's `f1`-`f5` do not,
  because no archive anywhere names what they mean - see
  `data_quality_report.md` point 5. A query grouping by `fault_type` across
  RE1/RE2 and RE3 together will silently mix "known semantic fault" rows
  with "opaque code" rows; `fault_code_raw` + `source_dataset` are provided
  specifically so that split can always be made explicit.
- **Timestamps are never treated as comparable across cases.** Every trial
  was recorded at its own real wall-clock time (2023-2024 for RE1,
  2024-01 for RE2, 2024-11/12 for RE3); `timestamp`/`time_window` are only
  meaningful *within* one `combined_case_id`, never across cases.

## Modality matrix (see modality_availability.csv for exact per-trial coverage)

| Source | metrics | logs | traces | root_cause_text |
|---|---|---|---|---|
| RE1-OB/SS/TT | yes | no | no | no |
| RE2-OB | yes | yes | yes | no |
| RE2-SS | yes | yes | **no** | no |
| RE2-TT | yes | yes | yes | no |
| RE3-OB | yes | yes | yes | no |
| RE3-SS | yes | yes | **effectively none** (13/30 files present, 0/30 contain usable spans) | partial (8/30 trials) |
| RE3-TT | yes | yes | yes | no |

## Files produced and their granularity

| File | Granularity | Notes |
|---|---|---|
| `combined_metrics.csv` | 1 row per (case, 1-min window, service, metric) | resampled from full-resolution per-source `metrics.csv` (count-weighted mean) - see preprocessing.yaml |
| `combined_logs.csv` | 1 row per anomalous log line | full fidelity for the rows that matter for RCA; non-anomalous rows summarized into `multimodal_features.csv` log_count instead |
| `combined_traces.csv` | 1 row per span, bounded sample | every error/timeout span kept + capped sample of normal spans per trial |
| `combined_dependency_edges.csv` | 1 row per (case, 1-min window, source_service, destination_service) | derived exclusively from observed trace parent/child relationships |
| `combined_multimodal_features.csv` | 1 row per (case, 1-min window, service) | the main model-input table: metrics + log/trace aggregates, zero ground-truth columns |
| `combined_labels.csv` / `combined_evaluation_labels.csv` | 1 row per case (736 rows) | ground truth only - kept structurally separate from every feature table |

## Recommended subsets (see README.md "Recommended use" for the full version)

- **Anomaly detection benchmark**: all 9 sources via `combined_metrics.csv` -
  every source has metrics, so this is the one file every trial contributes to.
- **Multimodal RCA benchmark**: RE2-OB + RE2-TT + RE3-OB + RE3-TT (full
  metrics+logs+traces); RE2-SS can join metrics+logs only; RE3-SS's traces/
  root-cause are too sparse to be a primary multimodal source but remain
  usable for metrics+logs RCA.
- **Fault-type-aware evaluation** (grouping by `fault_type` and expecting
  it to mean something): RE1 + RE2 only. Exclude RE3 from this specific
  cut, or evaluate RE3 solely on `root_cause_service` (still valid ground truth).
