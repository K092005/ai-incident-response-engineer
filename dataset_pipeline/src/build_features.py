"""Phase 4(B): per-source multimodal feature table.

Joins 1-minute-resampled metrics (pivoted wide: one column per metric_name)
with the 1-minute log and trace aggregates built by load_logs.py /
load_traces.py, keyed on (case_id, time_window, service). Writes
data/processed/<SOURCE>/multimodal_features.csv and, as a byproduct, the
resampled metrics used later by combine_datasets.py for combined_metrics.csv
(data/processed/<SOURCE>/metrics_1min.csv).

Only features derivable from pre-fault-outcome telemetry are included here
(cpu/mem/latency/error/log/trace stats) - no ground-truth fault_type,
root_cause_service or inject_time column is joined in, so this table cannot
leak labels into a model that consumes it (checked again in
validate_outputs.py's leakage test).
"""
from __future__ import annotations

import sys
import time

import pandas as pd

import common


def run_source(source: str) -> dict:
    schema = common.load_schema_mappings()
    app = schema["sources"][source]["application"]
    out_dir = f"{common.PROCESSED_DIR}/{source}"
    t0 = time.time()

    metrics_1min = common.resample_metrics_1min(f"{out_dir}/metrics.csv")
    metrics_1min.to_csv(f"{out_dir}/metrics_1min.csv", index=False)

    wide = metrics_1min.pivot_table(
        index=["case_id", "combined_case_id", "source_dataset", "time_window", "service"],
        columns="metric_name", values="value", aggfunc="mean",
    ).reset_index()
    wide.columns = [c if isinstance(c, str) else c for c in wide.columns]

    def read_or_empty(path, cols):
        try:
            return pd.read_csv(path)
        except pd.errors.EmptyDataError:
            return pd.DataFrame(columns=cols)

    logs_agg = read_or_empty(f"{out_dir}/logs_agg_1min.csv", ["case_id", "combined_case_id", "source_dataset", "time_window", "service", "log_count", "error_count", "exception_count", "timeout_count"])
    traces_agg = read_or_empty(f"{out_dir}/traces_agg_1min.csv", ["case_id", "combined_case_id", "source_dataset", "time_window", "service", "trace_request_count", "trace_error_count", "mean_trace_latency_ms", "max_trace_latency_ms"])

    merged = wide.merge(
        logs_agg[["combined_case_id", "time_window", "service", "log_count", "error_count", "exception_count", "timeout_count"]],
        on=["combined_case_id", "time_window", "service"], how="left",
    ).merge(
        traces_agg[["combined_case_id", "time_window", "service", "trace_request_count", "trace_error_count", "mean_trace_latency_ms", "max_trace_latency_ms"]],
        on=["combined_case_id", "time_window", "service"], how="left",
    )

    fill_cols = ["log_count", "error_count", "exception_count", "timeout_count", "trace_request_count", "trace_error_count"]
    merged[fill_cols] = merged[fill_cols].fillna(0)

    merged["has_metrics"] = True
    merged["has_logs"] = not logs_agg.empty
    merged["has_traces"] = not traces_agg.empty

    out_path = f"{out_dir}/multimodal_features.csv"
    merged.to_csv(out_path, index=False)
    elapsed = time.time() - t0
    print(f"[{source}] multimodal_features rows={len(merged)} cols={len(merged.columns)} ({elapsed:.1f}s)")
    return {"source": source, "application": app, "rows": len(merged), "columns": list(merged.columns), "elapsed_sec": round(elapsed, 1)}


if __name__ == "__main__":
    sources = sys.argv[1:] or common.SOURCES
    summaries = [run_source(s) for s in sources]
    common.write_source_summaries(f"{common.REPORTS_DIR}/build_features_summary.json", summaries)
