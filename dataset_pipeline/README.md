# AI Incident Response Engineer — Dataset Pipeline

Builds one unified, documented, project-ready dataset for the **AI Incident
Response Engineer** capstone (Agentic AIOps for anomaly detection, incident
correlation and root-cause analysis) out of 9 source archives: `RE1-OB`,
`RE1-SS`, `RE1-TT`, `RE2-OB`, `RE2-SS`, `RE2-TT`, `RE3-OB`, `RE3-SS`,
`RE3-TT`.

## What the sources actually are

These 9 zips are the **RCAEval benchmark** (3 generations, RE1/RE2/RE3, each
covering 3 microservice testbeds: Online Boutique "OB", Sock Shop "SS",
Train Ticket "TT"). Every trial is a fault-injection experiment: a fault is
injected into one named service at a known timestamp, and metrics/logs/
traces are collected around it. This gives every one of the **736** trials
in the 9 archives real ground truth (fault type + root-cause service +
injection time) for free — see `reports/dataset_inventory.csv` and
`reports/phase1_inspection.json` for the raw evidence this claim rests on.

| Generation | Modalities | Fault vocabulary |
|---|---|---|
| RE1 | metrics only | `cpu, mem, disk, delay, loss` (5 types, full factorial across all services) |
| RE2 | metrics + logs + traces (+cluster_info.json log-template legend); RE2-SS has no traces | `cpu, mem, disk, delay, loss, socket` (6 types, full factorial) |
| RE3 | metrics + logs + traces (RE3-SS's traces.csv files are all empty — effectively no trace modality for RE3-SS) | `f1..f5` opaque codes, **no legend exists anywhere in the archives** — kept undocumented, not guessed |

## Quickstart

```bash
pip install -r requirements.txt
cd src
python run_pipeline.py
```

Runs in a few minutes (the two large RE2-TT files dominate: ~90MB logs.csv
and ~24MB metrics.csv per trial × 90 trials). Outputs land in `data/processed/`
(per source), `data/combined/` (the unified dataset), `data/evaluation/`
(train/val/test case manifests) and `reports/`.

Run one phase at a time instead, e.g.:
```bash
python load_metrics.py RE2-OB RE2-TT
python validate_outputs.py
pytest ../tests
```

## Design decisions worth knowing before you use this

1. **No pre-extraction.** The 9 zips total ~5.1GB compressed / ~40GB
   uncompressed. Every script reads directly from the `.zip` files via
   `src/common.py`'s `SourceArchive` (streaming, read-only, never modifies
   the originals) instead of extracting everything to `data/raw/` first.
   `src/extract_archives.py` is provided if you want physical files for a
   specific source anyway. See `reports/data_quality_report.md`.
2. **Metrics source file.** Each trial's raw `metrics.csv`/`data.csv` is a
   cAdvisor dump of hundreds of monotonic counters. We use the benchmark's
   own pre-aggregated `simple_metrics.csv`/`simple_data.csv` wherever present
   (fallback order in `config/preprocessing.yaml`).
3. **Combined-view resolution.** Per-source `processed/<SOURCE>/metrics.csv`
   is full resolution (every second). Concatenating that across all 9
   sources would be >130M rows, so `combined_metrics.csv` and
   `combined_multimodal_features.csv` use a 1-minute resampling
   (`metrics_1min.csv`, correctly count-weighted, not a re-average-of-averages).
4. **Log/trace volume.** Every anomalous log line and every error/timeout
   span is kept verbatim; normal rows are summarized into 1-minute counts
   rather than duplicated wholesale (would be 10s of GB of mostly-repetitive
   text/spans with no RCA value). Full detail in `config/preprocessing.yaml`.
5. **RE3's `f1`-`f5` fault codes are never translated into a descriptive
   name** — no legend for them exists anywhere in the source archives, and
   inventing one would violate "don't fabricate missing data". RE1/RE2's
   `cpu/mem/disk/delay/loss/socket` codes ARE translated (to
   `CPU_SATURATION`/`MEMORY_LEAK`/etc.) because they're standard,
   unambiguous chaos-engineering stressor names — the raw code is always
   kept alongside as `fault_code_raw` either way.
6. **Ground truth that isn't there isn't invented.** `fault_end_time` and
   `affected_services` are emitted empty for every row — no source archive
   has a second timestamp or blast-radius annotation.

## Changes made during implementation (Oct 2026)

- **Log error heuristic:** HTTP 5xx codes now count only in a status context. Bare `500`/`503`/`504` matched latencies (`6.503 ms`) and card CVVs.
- **PII:** card numbers and CVVs logged by Online Boutique's payment service are redacted at load time (`preprocessing.yaml` → `pii_redaction`).
- **Log templates:** `load_logs.py` also writes per-minute counts of variable-masked messages (`log_masked_counts_1min.csv`). `build_log_templates.py` clusters them with Drain3.
- **Topology:** `config/topology/<app>.yaml` documents each application's architecture (marked `source: configured`). It supplements the observed trace graph, which misses services that emit no spans, and covers Sock Shop, which has no traces at all.
- **RE2-OB traces re-run** so the `frontendservice → frontend` alias is applied; all 16 validation checks are expected to pass.
- Per-stage `*_summary.json` reports now merge by source when a stage is re-run for a subset of sources.

## Directory layout

```
dataset_pipeline/
├── README.md, requirements.txt
├── config/
│   ├── schema_mappings.yaml      # apps/services/fault codes/file roles/canonical schemas
│   └── preprocessing.yaml        # every volume/resampling/detection policy, with rationale
├── data/
│   ├── raw/                      # empty by design (see "No pre-extraction" above); extract_archives.py fills a source on demand
│   ├── processed/<SOURCE>/       # metrics.csv, metrics_1min.csv, logs.csv, logs_agg_1min.csv,
│   │                             # traces.csv, traces_agg_1min.csv, dependency_edges.csv,
│   │                             # multimodal_features.csv, labels.csv  (one set per source)
│   ├── combined/                 # combined_{metrics,logs,traces,dependency_edges,
│   │                             # multimodal_features,labels,evaluation_labels}.csv  <- THE dataset
│   └── evaluation/                # train_cases.csv, val_cases.csv, test_cases.csv
├── reports/
│   ├── dataset_inventory.csv, modality_availability.csv, schema_mapping.csv
│   ├── data_quality_report.md, combination_report.md
│   ├── dependency_graph_<app>.{json,graphml}, dependency_graph_summary.md
│   ├── split_summary.json, validation_results.json
│   └── *_summary.json            # one per pipeline stage (row counts, skipped trials & why)
├── src/                           # see table below
└── tests/                         # pytest, asserts against the files actually produced
```

## src/ scripts

| Script | Phase | What it does |
|---|---|---|
| `common.py` | - | shared config/zip-streaming/case-identity helpers (not in the original brief's list, factored out because every other script needs it) |
| `inspect_archives.py` | 1 | walks every trial in every archive -> `dataset_inventory.csv`, `modality_availability.csv` |
| `normalize_schemas.py` | 1/3 | documents every column transformation -> `schema_mapping.csv`; also used by `validate_outputs.py` |
| `extract_archives.py` | 2 | optional on-demand physical extraction of one source |
| `load_metrics.py` | 2 | per-source `metrics.csv` (full resolution, long format) |
| `load_logs.py` | 2 | per-source `logs.csv` (anomalous rows) + `logs_agg_1min.csv` |
| `load_traces.py` | 2/3 | per-source `traces.csv` (bounded sample) + `dependency_edges.csv` + `traces_agg_1min.csv` |
| `prepare_labels.py` | 2/3 | per-source `labels.csv` (ground truth from folder name + `inject_time.txt` + `root_cause.txt`) |
| `build_log_templates.py` | 4D | Drain3 template clustering per application over the masked log messages written by `load_logs.py` -> `log_templates_1min.csv` per source, `event_id`/`log_template` filled in `logs.csv`, catalog `reports/log_templates_<app>.csv` |
| `build_features.py` | 4B | per-source `multimodal_features.csv` (+ `metrics_1min.csv`) |
| `combine_datasets.py` | 4 | concatenates all 9 sources' processed files into `data/combined/` |
| `build_dependency_graph.py` | 4C | one dependency graph per application (JSON + GraphML) from observed trace edges only |
| `create_splits.py` | 5 | case-level, stratified by (source, fault_type), train/val/test manifests |
| `validate_outputs.py` | 6 | automated checks -> `validation_results.json` + appended to `data_quality_report.md` |
| `run_pipeline.py` | all | runs every phase above in order |

## Recommended use

- **Anomaly detection**: `combined_metrics.csv` (1-min resampled, long
  format) or the per-source full-resolution `processed/<SOURCE>/metrics.csv`
  if you need per-second granularity for one source/app.
- **Multimodal RCA**: `combined_multimodal_features.csv` joined with
  `combined_dependency_edges.csv` (service topology/edge weights) — neither
  file contains any ground-truth column, so nothing here can leak into a
  model trained on it (checked by `tests/test_no_leakage.py`).
- **Evaluation**: `combined_evaluation_labels.csv` + `data/evaluation/*_cases.csv`.
  Compute Top-1/Top-3 accuracy and MRR against `root_cause_service`;
  detection latency against `fault_start_time`. Only RE2/RE3 sources have
  logs+traces for a full multimodal RCA evaluation; RE1 is metrics-only and
  RE3-SS has no usable traces (files present but empty — `has_traces` is
  corrected to `False` for it) — a model expecting all 3 modalities should
  filter on `has_logs`/`has_traces` rather than assume they're always present.
- **RE3's `f1`-`f5` cases**: usable for anomaly detection and for RCA
  evaluated purely on `root_cause_service` (still ground truth), but do not
  report results broken out "by fault type" for RE3 and claim they mean
  anything semantically — the type names are undocumented.
