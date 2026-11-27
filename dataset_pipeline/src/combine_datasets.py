"""Phase 4: combine all 9 per-source processed datasets into the single,
project-ready combined dataset.

Every combined file is a straightforward concatenation of the already
schema-normalized per-source files (load_metrics.py/load_logs.py/
load_traces.py/prepare_labels.py/build_features.py already did the hard
normalization work) - source_dataset + case_id + combined_case_id on every
row is what keeps provenance intact and prevents the "same numeric case id
across archives" collision. No cross-source joins are performed (none are
valid - see reports/combination_report.md): this is "one unified schema,
many preserved sources", not one undifferentiated table.

combined_metrics.csv uses the 1-minute-resampled metrics (metrics_1min.csv,
built by build_features.py), not the full-resolution per-source metrics.csv
- concatenating full resolution across all 9 sources would be ~130M rows;
see preprocessing.yaml and data_quality_report.md.
"""
from __future__ import annotations

import pandas as pd

import common


def concat_per_source(filename: str, sources=None) -> pd.DataFrame:
    sources = sources or common.SOURCES
    frames = []
    for s in sources:
        path = f"{common.PROCESSED_DIR}/{s}/{filename}"
        try:
            df = pd.read_csv(path, low_memory=False)
        except FileNotFoundError:
            continue
        if not df.empty:
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def main():
    common.ensure_dirs(common.COMBINED_DIR)

    print("combining metrics (1-min resampled)...")
    metrics = concat_per_source("metrics_1min.csv")
    metrics.to_csv(f"{common.COMBINED_DIR}/combined_metrics.csv", index=False)
    print(f"  combined_metrics.csv: {len(metrics)} rows")

    print("combining logs (anomalous rows)...")
    logs = concat_per_source("logs.csv")
    logs.to_csv(f"{common.COMBINED_DIR}/combined_logs.csv", index=False)
    print(f"  combined_logs.csv: {len(logs)} rows")

    print("combining log template counts (Drain3, 1-min)...")
    tmpl = concat_per_source("log_templates_1min.csv")
    tmpl.to_csv(f"{common.COMBINED_DIR}/combined_log_template_counts.csv", index=False)
    print(f"  combined_log_template_counts.csv: {len(tmpl)} rows")

    print("combining traces (bounded span sample)...")
    traces = concat_per_source("traces.csv")
    traces.to_csv(f"{common.COMBINED_DIR}/combined_traces.csv", index=False)
    print(f"  combined_traces.csv: {len(traces)} rows")

    print("combining dependency edges...")
    edges = concat_per_source("dependency_edges.csv")
    edges.to_csv(f"{common.COMBINED_DIR}/combined_dependency_edges.csv", index=False)
    print(f"  combined_dependency_edges.csv: {len(edges)} rows")

    print("combining multimodal features...")
    feats = concat_per_source("multimodal_features.csv")
    feats.to_csv(f"{common.COMBINED_DIR}/combined_multimodal_features.csv", index=False)
    print(f"  combined_multimodal_features.csv: {len(feats)} rows")

    print("combining labels...")
    labels = concat_per_source("labels.csv")

    # Correct has_traces to reflect ACTUALLY-parsed span data, not mere file
    # presence: RE3-SS ships a traces.csv in 13/30 trials but every one of
    # them is empty of real spans (header only / near-empty) -
    # prepare_labels.py's file-existence check alone wrongly claims
    # has_traces=True for those (has_logs needs no such correction: every
    # source's logs.csv that exists is a real, substantial file - "no
    # anomalous rows" there legitimately means "no anomalies", not "no logs").
    traced_cases = set(traces["combined_case_id"].unique()) if not traces.empty else set()
    # a case contributes a traces.csv row for every successfully-parsed
    # trial even if it has zero error spans (the bounded normal-span sample
    # is still written), so membership here is a true "did parsing succeed" signal.
    before_traces_true = int(labels["has_traces"].sum())
    labels["has_traces"] = labels["combined_case_id"].isin(traced_cases)
    after_traces_true = int(labels["has_traces"].sum())
    print(f"  has_traces corrected: {before_traces_true} -> {after_traces_true} cases flagged True (file-presence vs. actually-parsed)")

    labels.to_csv(f"{common.COMBINED_DIR}/combined_labels.csv", index=False)

    eval_labels = labels[[
        "case_id", "combined_case_id", "source_dataset", "application", "fault_type", "fault_code_raw",
        "root_cause_service", "fault_start_time", "fault_end_time", "affected_services",
        "has_root_cause_text", "root_cause_text",
    ]].copy()
    eval_labels.to_csv(f"{common.COMBINED_DIR}/combined_evaluation_labels.csv", index=False)
    print(f"  combined_labels.csv / combined_evaluation_labels.csv: {len(labels)} rows")

    summary = {
        "combined_metrics_rows": len(metrics),
        "combined_logs_rows": len(logs),
        "combined_log_template_counts_rows": len(tmpl),
        "combined_traces_rows": len(traces),
        "combined_dependency_edges_rows": len(edges),
        "combined_multimodal_features_rows": len(feats),
        "combined_labels_rows": len(labels),
        "sources_included": sorted(labels["source_dataset"].unique().tolist()) if not labels.empty else [],
    }
    common.write_json(f"{common.REPORTS_DIR}/combine_datasets_summary.json", summary)
    print(summary)


if __name__ == "__main__":
    main()
