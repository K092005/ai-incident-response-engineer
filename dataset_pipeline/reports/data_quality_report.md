# Data Quality Report

## Source material

9 archives, the RCAEval benchmark (3 generations × 3 microservice testbeds).
736 fault-injection trials total. Full counts: `dataset_inventory.csv`.
Per-modality coverage (not every trial in every archive has every file):
`modality_availability.csv`.

## On data/raw/ (why it's intentionally empty)

The 9 archives are ~5.1GB compressed but ~40GB uncompressed. Every
`src/*.py` script reads directly from the original `.zip` files (via
`common.SourceArchive`, Python's `zipfile` streaming API) rather than
extracting everything to `data/raw/` first. This:
- never modifies the original archives (same guarantee as extracting would give),
- avoids ~40GB of duplicate disk usage for no analytical benefit,
- is faster (no extract-then-read double I/O).

Full provenance is kept via `source_dataset` / `case_id` / `combined_case_id`
on every single output row instead of relying on directory structure.
`src/extract_archives.py` extracts any one source on demand if physical
files are specifically needed.

## Known irregularities found during Phase 1 inspection (not fixed, documented)

1. **RE2-OB's zip index lists 93 trial directories; only 91 contain any
   files.** 2 are empty placeholder directory entries with zero files
   inside (no `inject_time.txt`, no metrics, nothing) - excluded from every
   count in this pipeline (736 total trials, not 738).
2. **RE1-OB's `data.csv` has a duplicated `time` header** (the file was
   assembled by concatenating two frames side by side). Verified equal on
   sampled files; the duplicate column is dropped, not averaged or chosen
   arbitrarily - see `schema_mapping.csv`.
3. **RE3-SS's `traces.csv` is present (as a file) in only 13 of its 30
   trials, and every single one of those 13 is empty of real span data**
   (confirmed directly: `load_traces.py` parsed all 30 as empty/unusable,
   0 trials succeeded). `combine_datasets.py` corrects `has_traces` in
   `combined_labels.csv` to reflect this actual parsing outcome rather than
   mere file presence (see its "has_traces corrected" log line and
   `reports/combine_datasets_summary.json`); `load_traces.py` records every
   skipped trial and why in `reports/load_traces_summary.json`. RE3-SS has
   effectively **no usable trace modality at all** - this is a genuine
   source-data limitation, not a pipeline bug.
4. **RE3-SS's `root_cause.txt` exists in only 8 of its 30 trials.** Where
   present, it is one raw anomalous log line, kept verbatim as
   `root_cause_text` (free-text evidence), not parsed into a structured
   field - it was never meant to be one.
5. **RE3's fault codes (`f1`-`f5`, plus one `f3_1` variant seen once in
   RE3-TT) have no legend anywhere in the archives.** No README, manifest,
   or column names them. They are emitted as `fault_type='UNDOCUMENTED_F1'`
   etc. - the raw code is preserved as `fault_code_raw` - rather than guessed.
6. **RE2-SS ships no `traces.csv` at all** (Sock Shop's default deployment
   in that generation wasn't instrumented for distributed tracing the way
   Online Boutique/Train Ticket were via OTel/Istio). `has_traces=False` for
   every RE2-SS row; this is a real missing modality, not a parsing failure.
7. **RE1 (all 3 apps) ships metrics only** - no logs, no traces, by design
   of that benchmark generation.

## Log/trace volume handling (why combined_logs/combined_traces aren't "everything")

See `config/preprocessing.yaml` (`log_volume_policy`, `trace_processing_policy`)
for the exact, numbers-attached policy: every anomalous log line and every
error/timeout span is kept verbatim; non-anomalous rows are counted into
1-minute aggregates (feeding `multimodal_features.csv`) rather than
duplicated wholesale. Per-trial kept/skipped counts are in
`load_logs_summary.json` / `load_traces_summary.json` - nothing is dropped
without a number attached to it.

## Error/anomaly detection heuristic - one real bug caught and fixed during development

The log-anomaly keyword heuristic originally matched plain substrings
(`"500"`, `"503"`, `"504"`, ...). On real data this matched digits embedded
inside random hex request/user IDs (e.g. `...d875000161df79` contains
`"5000"`), flagging **100% of rows as anomalous** in testing. Fixed by
anchoring every keyword to word boundaries (`\b500\b`). Documented here
because it's exactly the kind of silent, plausible-looking failure this
report exists to surface - the fix and before/after counts were verified
directly against real RE3-SS log lines before being applied at full scale.

## Automated Validation Results

15/16 checks passed.

| Check | Passed | Detail |
|---|---|---|
| no_duplicate_case_ids_in_labels | PASS | 0 duplicate combined_case_id rows in combined_labels.csv |
| metrics_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| log_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| no_missing_service_in_metrics | PASS | 0 rows |
| no_missing_service_in_features | PASS | 0 rows |
| no_nan_metric_values | PASS | 0 NaN values in combined_metrics.value |
| no_inf_metric_values | PASS | 0 +/-inf values in combined_metrics.value |
| dependency_edge_services_known | FAIL | 11186 edges with unrecognized source_service, 2240 with unrecognized destination_service |
| case_id_mapping_consistent | PASS | 0 labels rows whose combined_case_id doesn't match source__case__trial / source_dataset |
| no_conflicting_labels_per_case | PASS | 0 combined_case_id values with inconsistent fault_type/root_cause_service |
| no_row_multiplication_in_features | PASS | 0 cases where multimodal_features has MORE rows than its own resampled metrics (would indicate a fan-out join bug) |
| has_logs_flag_plausible | PASS | 27 cases flagged has_logs=True with zero anomalous log rows (expected for cases with no anomalies logged, not an error) |
| no_label_leakage_in_features | PASS | leaked columns in combined_multimodal_features.csv: [] |
| no_label_leakage_in_metrics | PASS | leaked columns in combined_metrics.csv: [] |
| split_case_isolation | PASS | 0 case ids appear in more than one split |
| all_9_sources_represented_in_combined_labels | PASS | missing sources: [] |

## Automated Validation Results

16/16 checks passed.

| Check | Passed | Detail |
|---|---|---|
| no_duplicate_case_ids_in_labels | PASS | 0 duplicate combined_case_id rows in combined_labels.csv |
| metrics_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| log_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| no_missing_service_in_metrics | PASS | 0 rows |
| no_missing_service_in_features | PASS | 0 rows |
| no_nan_metric_values | PASS | 0 NaN values in combined_metrics.value |
| no_inf_metric_values | PASS | 0 +/-inf values in combined_metrics.value |
| dependency_edge_services_known | PASS | 0 edges with unrecognized source_service, 0 with unrecognized destination_service |
| case_id_mapping_consistent | PASS | 0 labels rows whose combined_case_id doesn't match source__case__trial / source_dataset |
| no_conflicting_labels_per_case | PASS | 0 combined_case_id values with inconsistent fault_type/root_cause_service |
| no_row_multiplication_in_features | PASS | 0 cases where multimodal_features has MORE rows than its own resampled metrics (would indicate a fan-out join bug) |
| has_logs_flag_plausible | PASS | 70 cases flagged has_logs=True with zero anomalous log rows (expected for cases with no anomalies logged, not an error) |
| no_label_leakage_in_features | PASS | leaked columns in combined_multimodal_features.csv: [] |
| no_label_leakage_in_metrics | PASS | leaked columns in combined_metrics.csv: [] |
| split_case_isolation | PASS | 0 case ids appear in more than one split |
| all_9_sources_represented_in_combined_labels | PASS | missing sources: [] |

## Automated Validation Results

16/16 checks passed.

| Check | Passed | Detail |
|---|---|---|
| no_duplicate_case_ids_in_labels | PASS | 0 duplicate combined_case_id rows in combined_labels.csv |
| metrics_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| log_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| no_missing_service_in_metrics | PASS | 0 rows |
| no_missing_service_in_features | PASS | 0 rows |
| no_nan_metric_values | PASS | 0 NaN values in combined_metrics.value |
| no_inf_metric_values | PASS | 0 +/-inf values in combined_metrics.value |
| dependency_edge_services_known | PASS | 0 edges with unrecognized source_service, 0 with unrecognized destination_service |
| case_id_mapping_consistent | PASS | 0 labels rows whose combined_case_id doesn't match source__case__trial / source_dataset |
| no_conflicting_labels_per_case | PASS | 0 combined_case_id values with inconsistent fault_type/root_cause_service |
| no_row_multiplication_in_features | PASS | 0 cases where multimodal_features has MORE rows than its own resampled metrics (would indicate a fan-out join bug) |
| has_logs_flag_plausible | PASS | 70 cases flagged has_logs=True with zero anomalous log rows (expected for cases with no anomalies logged, not an error) |
| no_label_leakage_in_features | PASS | leaked columns in combined_multimodal_features.csv: [] |
| no_label_leakage_in_metrics | PASS | leaked columns in combined_metrics.csv: [] |
| split_case_isolation | PASS | 0 case ids appear in more than one split |
| all_9_sources_represented_in_combined_labels | PASS | missing sources: [] |

## Automated Validation Results

16/16 checks passed.

| Check | Passed | Detail |
|---|---|---|
| no_duplicate_case_ids_in_labels | PASS | 0 duplicate combined_case_id rows in combined_labels.csv |
| metrics_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| log_timestamps_in_range | PASS | 0 rows outside [2019,2027] |
| no_missing_service_in_metrics | PASS | 0 rows |
| no_missing_service_in_features | PASS | 0 rows |
| no_nan_metric_values | PASS | 0 NaN values in combined_metrics.value |
| no_inf_metric_values | PASS | 0 +/-inf values in combined_metrics.value |
| dependency_edge_services_known | PASS | 0 edges with unrecognized source_service, 0 with unrecognized destination_service |
| case_id_mapping_consistent | PASS | 0 labels rows whose combined_case_id doesn't match source__case__trial / source_dataset |
| no_conflicting_labels_per_case | PASS | 0 combined_case_id values with inconsistent fault_type/root_cause_service |
| no_row_multiplication_in_features | PASS | 0 cases where multimodal_features has MORE rows than its own resampled metrics (would indicate a fan-out join bug) |
| has_logs_flag_plausible | PASS | 70 cases flagged has_logs=True with zero anomalous log rows (expected for cases with no anomalies logged, not an error) |
| no_label_leakage_in_features | PASS | leaked columns in combined_multimodal_features.csv: [] |
| no_label_leakage_in_metrics | PASS | leaked columns in combined_metrics.csv: [] |
| split_case_isolation | PASS | 0 case ids appear in more than one split |
| all_9_sources_represented_in_combined_labels | PASS | missing sources: [] |
