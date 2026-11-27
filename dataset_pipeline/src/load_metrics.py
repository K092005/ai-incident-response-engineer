"""Phase 2: per-source metrics extraction.

For every trial in a source archive, reads the chosen metrics file (see
preprocessing.yaml metrics_source_policy), melts its wide per-service
columns into the canonical long format, and writes one
data/processed/<SOURCE>/metrics.csv per source (full resolution, every
trial). Run standalone: `python load_metrics.py [SOURCE ...]` (default: all).
"""
from __future__ import annotations

import sys
import time

import pandas as pd

import common

SUFFIXES = [
    "_container-cpu-system-seconds-total",
    "_latency-50", "_latency-90",
    "_workload", "_diskio", "_socket", "_error", "_cpu", "_mem", "_load", "_latency",
]


def split_metric_column(col: str) -> tuple[str, str] | None:
    for suf in SUFFIXES:
        if col.endswith(suf):
            return col[: -len(suf)], suf.lstrip("_")

    return None


def process_trial_metrics(archive: "common.SourceArchive", case_folder: str, trial: str) -> pd.DataFrame | None:
    fname = archive.pick_metrics_file(case_folder, trial)
    if fname is None:
        return None
    buf = archive.open_member(case_folder, trial, fname)
    df = pd.read_csv(buf, low_memory=False)
    # RE1-OB's data.csv repeats a 'time' header; pandas renames the dup to 'time.1'.
    time_cols = [c for c in df.columns if c == "time" or c.startswith("time.")]
    if not time_cols:
        return None
    time_col = time_cols[0]
    df = df.rename(columns={time_col: "__timestamp__"})
    drop_cols = [c for c in time_cols if c != time_col]
    df = df.drop(columns=drop_cols, errors="ignore")

    value_cols = [c for c in df.columns if c != "__timestamp__"]
    parsed = {c: split_metric_column(c) for c in value_cols}
    keep_cols = [c for c, p in parsed.items() if p is not None]
    if not keep_cols:
        return None

    long_df = df[["__timestamp__"] + keep_cols].melt(
        id_vars="__timestamp__", value_vars=keep_cols, var_name="_col", value_name="value"
    )
    col_service = {c: p[0] for c, p in parsed.items() if p is not None}
    col_metric = {c: p[1] for c, p in parsed.items() if p is not None}
    long_df["service"] = long_df["_col"].map(col_service)
    long_df["metric_name"] = long_df["_col"].map(col_metric)
    long_df = long_df.drop(columns="_col")
    long_df = long_df.dropna(subset=["value"])
    long_df = long_df.rename(columns={"__timestamp__": "timestamp"})
    long_df["timestamp"] = pd.to_numeric(long_df["timestamp"], errors="coerce")
    long_df = long_df.dropna(subset=["timestamp"])
    return long_df[["timestamp", "service", "metric_name", "value"]]


def run_source(source: str) -> dict:
    schema = common.load_schema_mappings()
    app = schema["sources"][source]["application"]
    out_path = f"{common.PROCESSED_DIR}/{source}/metrics.csv"
    common.ensure_dirs(f"{common.PROCESSED_DIR}/{source}")

    rows_written = 0
    trials_ok = 0
    trials_skipped = []
    t0 = time.time()
    first_write = True

    with common.SourceArchive(source) as archive, open(out_path, "w", encoding="utf-8", newline="") as out_f:
        for case_folder, trial in archive.sorted_trials():
            service_raw, fault_code = common.parse_case_folder(case_folder)
            case_id = f"{case_folder}/{trial}"
            cid = common.combined_case_id(source, case_folder, trial)
            try:
                long_df = process_trial_metrics(archive, case_folder, trial)
            except Exception as e:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": str(e)})
                continue
            if long_df is None or long_df.empty:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": "no metrics file / empty"})
                continue
            long_df.insert(0, "case_id", case_id)
            long_df.insert(1, "combined_case_id", cid)
            long_df.insert(2, "source_dataset", source)
            long_df.to_csv(out_f, header=first_write, index=False, mode="a", lineterminator="\n")
            first_write = False
            rows_written += len(long_df)
            trials_ok += 1
            if trials_ok % 10 == 0:
                print(f"  [{source}] {trials_ok} trials done, {rows_written} rows so far ({time.time()-t0:.1f}s)", flush=True)

    elapsed = time.time() - t0
    summary = {
        "source": source, "application": app, "trials_ok": trials_ok,
        "trials_skipped": len(trials_skipped), "skipped_detail": trials_skipped,
        "rows_written": rows_written, "elapsed_sec": round(elapsed, 1),
        "output": out_path,
    }
    print(f"[{source}] trials_ok={trials_ok} skipped={len(trials_skipped)} rows={rows_written} ({elapsed:.1f}s)")
    return summary


if __name__ == "__main__":
    sources = sys.argv[1:] or common.SOURCES
    summaries = [run_source(s) for s in sources]
    common.write_source_summaries(f"{common.REPORTS_DIR}/load_metrics_summary.json", summaries)
