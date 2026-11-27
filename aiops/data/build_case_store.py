"""Builds the per-case store: artifacts/case_store/<combined_case_id>/

    metrics_10s.parquet        timestamp, service, <canonical metrics>   (detection resolution)
    features_1min.parquet      timestamp, service, <canonical metrics>, log/trace aggregates
    log_templates_1min.parquet timestamp, service, event_id, count
    logs.parquet               anomalous log lines (redacted), with event_id/log_template
    edges_1min.parquet         timestamp, source_service, destination_service, request_count, ...
    spans.parquet              span sample (all error spans + capped normal sample)
    meta.json                  source, application, case_id, modality flags, time range, services

The store contains NO ground truth: fault type, root cause and injection
time stay in dataset_pipeline's label files and are read only by
aiops.data.labels (evaluation / training code).

Usage:
    python -m aiops.data.build_case_store metrics [SOURCE ...]   # per-second -> 10 s (slow, ~15 min)
    python -m aiops.data.build_case_store tables                 # everything else from data/combined
    python -m aiops.data.build_case_store meta                   # meta.json only
    python -m aiops.data.build_case_store all
"""
from __future__ import annotations

import json
import sys
import time

import pandas as pd

from aiops import config
from aiops.data import harmonize as H

SOURCES = ["RE1-OB", "RE1-SS", "RE1-TT", "RE2-OB", "RE2-SS", "RE2-TT", "RE3-OB", "RE3-SS", "RE3-TT"]
CHUNK = 5_000_000


def case_dir(cid: str):
    d = config.CASE_STORE / cid
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_metrics(source: str) -> int:
    """Per-second long metrics -> 10 s wide canonical metrics, one parquet per case."""
    app = H.application_of(source)
    path = config.PROCESSED_DIR / source / "metrics.csv"
    step = config.DETECT_STEP_SEC
    sums = []
    t0 = time.time()
    for chunk in pd.read_csv(path, usecols=["combined_case_id", "timestamp", "service", "metric_name", "value"],
                             chunksize=CHUNK, dtype={"combined_case_id": "category", "service": "category",
                                                     "metric_name": "category"}):
        chunk = chunk.dropna(subset=["value"])
        chunk["timestamp"] = (chunk["timestamp"] // step * step).astype("int64")
        g = chunk.groupby(["combined_case_id", "timestamp", "service", "metric_name"], observed=True)["value"] \
            .agg(["sum", "count"]).reset_index()
        sums.append(g)
    allg = pd.concat(sums, ignore_index=True)
    for c in ("combined_case_id", "service", "metric_name"):
        allg[c] = allg[c].astype(str)
    allg = allg.groupby(["combined_case_id", "timestamp", "service", "metric_name"], as_index=False)[["sum", "count"]].sum()
    allg["value"] = allg["sum"] / allg["count"]
    wide = allg.pivot_table(index=["combined_case_id", "timestamp", "service"], columns="metric_name",
                            values="value", aggfunc="mean").reset_index()
    wide.columns.name = None
    wide = H.harmonize_wide(wide)
    wide = H.drop_pseudo(wide, app)
    n = 0
    for cid, g in wide.groupby("combined_case_id"):
        g = g.drop(columns=["combined_case_id"]).sort_values(["timestamp", "service"])
        g[["timestamp", "service"] + H.CANONICAL_METRICS].to_parquet(case_dir(cid) / "metrics_10s.parquet", index=False)
        n += 1
    print(f"[metrics {source}] {n} cases, {len(wide)} rows ({time.time()-t0:.0f}s)", flush=True)
    return n


def _split_write(df: pd.DataFrame, filename: str, rename_time: str | None = None) -> int:
    if df.empty:
        return 0
    if rename_time:
        df = df.rename(columns={rename_time: "timestamp"})
    drop = [c for c in ("case_id", "source_dataset") if c in df.columns]
    df = df.drop(columns=drop)
    n = 0
    for cid, g in df.groupby("combined_case_id"):
        g.drop(columns=["combined_case_id"]).to_parquet(case_dir(cid) / filename, index=False)
        n += 1
    return n


def _apply_aliases(df: pd.DataFrame, cols: list[str], labels: pd.DataFrame) -> pd.DataFrame:
    app_of = labels.set_index("combined_case_id")["application"]
    df = df.copy()
    apps = df["combined_case_id"].map(app_of)
    for app in apps.dropna().unique():
        aliases = H.service_aliases(app)
        if not aliases:
            continue
        m = apps == app
        for c in cols:
            df.loc[m, c] = df.loc[m, c].replace(aliases)
    return df


def write_meta(labels: pd.DataFrame | None = None) -> None:
    """meta.json per case: provenance + modality flags + time range + services.
    Deliberately excludes fault type / root cause / injection time."""
    print("meta...", flush=True)
    if labels is None:
        labels = pd.read_csv(config.COMBINED_DIR / "combined_labels.csv")
    for row in labels.itertuples(index=False):
        cid = row.combined_case_id
        d = case_dir(cid)
        meta = {
            "combined_case_id": cid, "case_id": row.case_id, "source_dataset": row.source_dataset,
            "application": row.application, "has_metrics": bool(row.has_metrics),
            "has_logs": bool(row.has_logs), "has_traces": bool(row.has_traces),
        }
        mp = d / "metrics_10s.parquet"
        if mp.exists():
            m = pd.read_parquet(mp, columns=["timestamp", "service"])
            meta.update(start=int(m["timestamp"].min()), end=int(m["timestamp"].max()) + config.DETECT_STEP_SEC,
                        services=sorted(m["service"].unique().tolist()))
        (d / "meta.json").write_text(json.dumps(meta, indent=1))


def build_tables() -> None:
    t0 = time.time()
    C = config.COMBINED_DIR
    labels = pd.read_csv(C / "combined_labels.csv")

    print("features...", flush=True)
    feats = pd.read_csv(C / "combined_multimodal_features.csv", low_memory=False)
    feats = H.harmonize_wide(feats)
    feats = feats.merge(labels[["combined_case_id", "application"]], on="combined_case_id")
    feats = pd.concat([H.drop_pseudo(g, app) for app, g in feats.groupby("application")], ignore_index=True)
    keep = ["combined_case_id", "time_window", "service"] + H.CANONICAL_METRICS + H.LOG_TRACE_COLUMNS
    _split_write(feats[keep], "features_1min.parquet", rename_time="time_window")

    print("log templates...", flush=True)
    try:
        tmpl = pd.read_csv(C / "combined_log_template_counts.csv")
        _split_write(tmpl, "log_templates_1min.parquet", rename_time="time_window")
    except FileNotFoundError:
        print("  combined_log_template_counts.csv missing - run dataset_pipeline build_log_templates first")

    print("logs...", flush=True)
    logs = pd.read_csv(C / "combined_logs.csv", low_memory=False,
                       dtype={"event_id": str, "log_template": str, "log_level": str, "message": str})
    _split_write(logs, "logs.parquet")

    print("edges...", flush=True)
    edges = pd.read_csv(C / "combined_dependency_edges.csv")
    edges = _apply_aliases(edges, ["source_service", "destination_service"], labels)
    _split_write(edges, "edges_1min.parquet", rename_time="time_window")

    print("spans...", flush=True)
    spans = pd.read_csv(C / "combined_traces.csv", low_memory=False, dtype={"trace_id": str, "span_id": str,
                                                                          "parent_span_id": str, "operation": str})
    spans = _apply_aliases(spans, ["source_service", "destination_service"], labels)
    _split_write(spans, "spans.parquet")

    write_meta(labels)
    print(f"tables done ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    srcs = sys.argv[2:] or SOURCES
    if what in ("metrics", "all"):
        for s in srcs:
            build_metrics(s)
    if what in ("tables", "all"):
        build_tables()
    if what == "meta":
        write_meta()
