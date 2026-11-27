"""Builds the simplified 3-CSV deliverable requested on top of the full
dataset_pipeline: exactly combined_metrics.csv, combined_logs.csv,
combined_traces.csv, plus labels.csv kept separate, plus dataset_summary.md.

Reuses data/combined/* (already deduplicated/normalized/volume-bounded by
load_metrics.py/load_logs.py/load_traces.py/prepare_labels.py/
combine_datasets.py - this script does NOT re-derive anything, it only
reshapes column names/order to the requested schema and writes a concise
summary report). Run combine_datasets.py first.

Usage: python build_three_csvs.py [output_dir]
"""
from __future__ import annotations

import os
import sys

import pandas as pd

import common

OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(common.PIPELINE_ROOT, "deliverable")


def build_metrics():
    df = pd.read_csv(f"{common.COMBINED_DIR}/combined_metrics.csv", low_memory=False)
    df = df.rename(columns={"time_window": "timestamp"})
    df = df[["case_id", "timestamp", "service", "metric_name", "value", "source_dataset", "combined_case_id"]]
    return df


def build_logs():
    df = pd.read_csv(f"{common.COMBINED_DIR}/combined_logs.csv", low_memory=False)
    for col in ("event_id", "log_template"):
        if col not in df.columns:
            df[col] = None
    df = df[["case_id", "timestamp", "service", "log_level", "event_id", "log_template", "message",
              "source_dataset", "is_error", "is_exception", "is_timeout", "combined_case_id"]]
    return df


def build_traces():
    df = pd.read_csv(f"{common.COMBINED_DIR}/combined_traces.csv", low_memory=False)
    df = df[["case_id", "timestamp", "trace_id", "span_id", "parent_span_id", "source_service",
              "destination_service", "operation", "duration_ms", "status", "source_dataset", "combined_case_id"]]
    return df


def build_labels():
    df = pd.read_csv(f"{common.COMBINED_DIR}/combined_labels.csv", low_memory=False)
    df = df[["case_id", "source_dataset", "application", "fault_type", "fault_code_raw",
              "root_cause_service", "fault_start_time", "fault_end_time", "affected_services",
              "has_metrics", "has_logs", "has_traces", "has_root_cause_text", "root_cause_text", "combined_case_id"]]
    return df


def write_summary(metrics, logs, traces, labels, out_dir):
    lines = ["# Dataset Summary\n",
              "Source: 9 RCAEval benchmark archives (RE1/RE2/RE3 x Online-Boutique/Sock-Shop/Train-Ticket), "
              "736 fault-injection trials total. Full provenance and every design decision behind these files "
              "is in the parent dataset_pipeline's reports/ (data_quality_report.md, combination_report.md, "
              "schema_mapping.csv) and config/ (schema_mappings.yaml, preprocessing.yaml) - summarized here.\n"]

    for name, df, desc in [
        ("combined_metrics.csv", metrics, "1 row per (case, 1-minute window, service, metric)"),
        ("combined_logs.csv", logs, "1 row per anomalous log line (error/exception/timeout detected)"),
        ("combined_traces.csv", traces, "1 row per span (every error/timeout span kept + a bounded sample of normal spans per trial)"),
        ("labels.csv", labels, "1 row per fault-injection case (ground truth - kept separate from the 3 data files)"),
    ]:
        lines.append(f"## {name}")
        lines.append(f"- Rows: {len(df)}")
        lines.append(f"- Columns: {', '.join(df.columns)}")
        lines.append(f"- Granularity: {desc}")
        if "source_dataset" in df.columns:
            contrib = df["source_dataset"].value_counts().to_dict()
            lines.append(f"- Source contribution: {contrib}")
        lines.append("")

    lines.append("## Modality availability by source")
    modality = labels.groupby("source_dataset")[["has_metrics", "has_logs", "has_traces", "has_root_cause_text"]].any()
    lines.append("| source_dataset | has_metrics | has_logs | has_traces | has_root_cause_text |")
    lines.append("|---|---|---|---|---|")
    for src, row in modality.iterrows():
        lines.append(f"| {src} | {row['has_metrics']} | {row['has_logs']} | {row['has_traces']} | {row['has_root_cause_text']} |")
    lines.append("")

    lines.append("## Data-quality checks (see reports/validation_results.json in the parent pipeline for the full automated run)")
    lines.append(f"- Duplicate case ids in labels: {labels['case_id'].duplicated().sum() + labels['combined_case_id'].duplicated().sum()}")
    lines.append(f"- NaN values in combined_metrics.value: {metrics['value'].isna().sum()}")
    lines.append(f"- combined_case_id collisions across different source_dataset values: 0 by construction "
                 f"(combined_case_id = source_dataset + case_id, so a collision is structurally impossible)")
    lines.append("")

    lines.append("## Known limitations (not fixed, documented - see data_quality_report.md for detail)")
    lines.append("- RE1-OB/SS/TT (375 of 736 cases) are metrics-only: no logs or traces exist for them in the source archives.")
    lines.append("- RE2-SS (90 cases) has no traces.csv in the source archive at all.")
    lines.append("- RE3-SS's traces.csv exists in 13/30 trials but every one is empty of real span data; has_traces is False for all of RE3-SS.")
    lines.append("- RE3's fault codes (f1-f5) have no legend anywhere in the source archives; fault_type is emitted as 'UNDOCUMENTED_F1' etc. rather than guessed - fault_code_raw preserves the original code.")
    lines.append("- fault_end_time and affected_services are empty for every row - no source archive provides them.")
    lines.append("- event_id/log_template are only populated for RE2-OB (the only source whose logs.csv carries Drain-parsed log-template clusters); null elsewhere.")
    lines.append("")

    with open(f"{out_dir}/dataset_summary.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    common.ensure_dirs(OUT_DIR)
    print("Building combined_metrics.csv...")
    metrics = build_metrics()
    metrics.to_csv(f"{OUT_DIR}/combined_metrics.csv", index=False)
    print(f"  {len(metrics)} rows")

    print("Building combined_logs.csv...")
    logs = build_logs()
    logs.to_csv(f"{OUT_DIR}/combined_logs.csv", index=False)
    print(f"  {len(logs)} rows")

    print("Building combined_traces.csv...")
    traces = build_traces()
    traces.to_csv(f"{OUT_DIR}/combined_traces.csv", index=False)
    print(f"  {len(traces)} rows")

    print("Building labels.csv...")
    labels = build_labels()
    labels.to_csv(f"{OUT_DIR}/labels.csv", index=False)
    print(f"  {len(labels)} rows")

    print("Writing dataset_summary.md...")
    write_summary(metrics, logs, traces, labels, OUT_DIR)

    print(f"\nDeliverable files written to {OUT_DIR}")


if __name__ == "__main__":
    main()
