"""Phase 2/3: per-source trace extraction and dependency-edge derivation.

traces.csv files can hold millions of spans (up to ~120MB/trial). Per trial
we do ONE vectorized pass:
  1. build destination_service = serviceName, source_service = lookup of
     parentSpanID against this trial's own spanID->serviceName map (a span
     with no resolvable parent is a trace root, not a cross-service edge -
     excluded from dependency edges, matching the brief's "do not fabricate
     service relationships" instruction).
  2. aggregate into 1-minute (source_service, destination_service) edges
     -> data/processed/<SOURCE>/dependency_edges.csv
  3. aggregate into 1-minute per-service request/error/latency stats
     -> data/processed/<SOURCE>/traces_agg_1min.csv (feeds build_features.py)
  4. write a bounded, schema-standardized span sample to
     data/processed/<SOURCE>/traces.csv: EVERY error/timeout span kept
     verbatim, normal spans capped at MAX_NORMAL_SPANS_PER_TRIAL (systematic
     sample) - see preprocessing.yaml trace_processing_policy. Nothing is
     dropped silently: kept/dropped counts are in reports/load_traces_summary.json.

duration/startTime are in MICROSECONDS (verified against startTimeMillis in
Phase 1 inspection: startTimeMillis/1e3 == startTime/1e6 to 3 decimals).
"""
from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd

import common

MAX_NORMAL_SPANS_PER_TRIAL = 2000


def process_trial_traces(archive: "common.SourceArchive", case_folder: str, trial: str, fname: str, service_aliases: dict | None = None):
    buf = archive.open_member(case_folder, trial, fname)
    df = pd.read_csv(buf, usecols=["traceID", "spanID", "serviceName", "operationName", "startTime", "duration", "statusCode", "parentSpanID"], low_memory=False)
    if df.empty:
        return None
    if service_aliases:
        df["serviceName"] = df["serviceName"].replace(service_aliases)
    df["startTime"] = pd.to_numeric(df["startTime"], errors="coerce")
    df["duration"] = pd.to_numeric(df["duration"], errors="coerce")
    df["statusCode"] = pd.to_numeric(df["statusCode"], errors="coerce")
    df = df.dropna(subset=["startTime"])
    if df.empty:
        return None

    df["timestamp"] = df["startTime"] / 1e6
    df["duration_ms"] = df["duration"] / 1000.0
    df["is_error"] = df["statusCode"].notna() & (df["statusCode"] != 0)

    span_to_service = df.drop_duplicates("spanID").set_index("spanID")["serviceName"]
    df["source_service"] = df["parentSpanID"].map(span_to_service)
    df["destination_service"] = df["serviceName"]
    df["time_window"] = (df["timestamp"] // 60 * 60).astype("int64")

    # 2. dependency edges (only rows with a resolved parent = real cross-service call)
    edge_rows = df.dropna(subset=["source_service"])
    edges = edge_rows.groupby(["time_window", "source_service", "destination_service"], as_index=False).agg(
        request_count=("duration_ms", "size"),
        mean_latency_ms=("duration_ms", "mean"),
        max_latency_ms=("duration_ms", "max"),
        error_count=("is_error", "sum"),
    )
    if not edges.empty:
        error_ratio = edges["error_count"] / edges["request_count"]
        latency_ratio = (edges["mean_latency_ms"] / 1000.0).clip(upper=1.0)
        edges["edge_weight"] = (0.6 * error_ratio + 0.4 * latency_ratio).clip(0, 1).round(4)

    # 3. per-service trace features
    svc_agg = df.groupby(["time_window", "destination_service"], as_index=False).agg(
        trace_request_count=("duration_ms", "size"),
        trace_error_count=("is_error", "sum"),
        mean_trace_latency_ms=("duration_ms", "mean"),
        max_trace_latency_ms=("duration_ms", "max"),
    ).rename(columns={"destination_service": "service"})

    # 4. bounded span sample for the standardized traces.csv output
    error_spans = df[df["is_error"]]
    normal_spans = df[~df["is_error"]]
    if len(normal_spans) > MAX_NORMAL_SPANS_PER_TRIAL:
        step = max(1, len(normal_spans) // MAX_NORMAL_SPANS_PER_TRIAL)
        normal_spans = normal_spans.iloc[::step].head(MAX_NORMAL_SPANS_PER_TRIAL)
    span_sample = pd.concat([error_spans, normal_spans], ignore_index=True)
    span_sample = span_sample.rename(columns={"traceID": "trace_id", "spanID": "span_id", "parentSpanID": "parent_span_id", "operationName": "operation", "statusCode": "status"})
    span_sample = span_sample[["timestamp", "trace_id", "span_id", "parent_span_id", "source_service", "destination_service", "operation", "duration_ms", "status"]]

    counts = {"total_spans": len(df), "error_spans": int(df["is_error"].sum()), "normal_spans_kept": len(normal_spans), "edges_rows": len(edges)}
    return edges, svc_agg, span_sample, counts


def run_source(source: str) -> dict:
    schema = common.load_schema_mappings()
    src_cfg = schema["sources"][source]
    app = src_cfg["application"]
    traces_candidates = src_cfg.get("traces_file", [])
    service_aliases = schema["applications"].get(app, {}).get("trace_service_name_aliases", {})
    out_dir = f"{common.PROCESSED_DIR}/{source}"
    common.ensure_dirs(out_dir)
    edges_path = f"{out_dir}/dependency_edges.csv"
    agg_path = f"{out_dir}/traces_agg_1min.csv"
    spans_path = f"{out_dir}/traces.csv"

    if not traces_candidates:
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "source_service", "destination_service", "request_count", "mean_latency_ms", "max_latency_ms", "error_count", "edge_weight"]).to_csv(edges_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "service", "trace_request_count", "trace_error_count", "mean_trace_latency_ms", "max_trace_latency_ms"]).to_csv(agg_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "timestamp", "trace_id", "span_id", "parent_span_id", "source_service", "destination_service", "operation", "duration_ms", "status"]).to_csv(spans_path, index=False)
        print(f"[{source}] no traces modality - wrote empty schema files")
        return {"source": source, "application": app, "has_traces": False, "trials_ok": 0}

    trials_ok, trials_skipped = 0, []
    total_counts = {"total_spans": 0, "error_spans": 0, "normal_spans_kept": 0, "edges_rows": 0}
    t0 = time.time()
    first = {"edges": True, "agg": True, "spans": True}
    with common.SourceArchive(source) as archive, \
         open(edges_path, "w", encoding="utf-8", newline="") as ef, \
         open(agg_path, "w", encoding="utf-8", newline="") as gf, \
         open(spans_path, "w", encoding="utf-8", newline="") as sf:
        for case_folder, trial in archive.sorted_trials():
            files = archive.trial_files(case_folder, trial)
            fname = next((c for c in traces_candidates if c in files), None)
            case_id = f"{case_folder}/{trial}"
            cid = common.combined_case_id(source, case_folder, trial)
            if fname is None:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": "no traces file present"})
                continue
            try:
                result = process_trial_traces(archive, case_folder, trial, fname, service_aliases)
            except Exception as e:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": str(e)})
                continue
            if result is None:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": "empty/unparseable traces.csv"})
                continue
            edges, svc_agg, span_sample, counts = result
            for key_df, path_f, key in [(edges, ef, "edges"), (svc_agg, gf, "agg"), (span_sample, sf, "spans")]:
                d = key_df.copy()
                d.insert(0, "case_id", case_id)
                d.insert(1, "combined_case_id", cid)
                d.insert(2, "source_dataset", source)
                d.to_csv(path_f, header=first[key], index=False, mode="a", lineterminator="\n")
                first[key] = False
            for k in total_counts:
                total_counts[k] += counts[k]
            trials_ok += 1
            if trials_ok % 10 == 0:
                print(f"  [{source}] {trials_ok} trials done, {total_counts['total_spans']} spans seen so far ({time.time()-t0:.1f}s)", flush=True)

    if trials_ok == 0:
        # Every trial failed to parse (e.g. RE3-SS: traces.csv present but
        # empty in all 30 trials) - the per-trial loop never wrote a
        # header, leaving a zero-byte file that pandas can't even read as
        # "empty with columns". Write the correct empty schema instead.
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "source_service", "destination_service", "request_count", "mean_latency_ms", "max_latency_ms", "error_count", "edge_weight"]).to_csv(edges_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "service", "trace_request_count", "trace_error_count", "mean_trace_latency_ms", "max_trace_latency_ms"]).to_csv(agg_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "timestamp", "trace_id", "span_id", "parent_span_id", "source_service", "destination_service", "operation", "duration_ms", "status"]).to_csv(spans_path, index=False)

    elapsed = time.time() - t0
    summary = {
        "source": source, "application": app, "has_traces": True, "trials_ok": trials_ok,
        "trials_skipped": len(trials_skipped), "skipped_detail": trials_skipped,
        **total_counts, "elapsed_sec": round(elapsed, 1),
    }
    print(f"[{source}] trials_ok={trials_ok} skipped={len(trials_skipped)} total_spans={total_counts['total_spans']} ({elapsed:.1f}s)")
    return summary


if __name__ == "__main__":
    sources = sys.argv[1:] or common.SOURCES
    summaries = [run_source(s) for s in sources]
    common.write_source_summaries(f"{common.REPORTS_DIR}/load_traces_summary.json", summaries)
