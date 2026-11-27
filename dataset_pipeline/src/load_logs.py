"""Phase 2: per-source log extraction.

Reads logs.csv per trial (RE1 has none; RE2/RE3 do - see
modality_availability.csv). Applies the error/exception/timeout detection
heuristic from preprocessing.yaml (structured level/error columns first,
keyword fallback otherwise), then per log_volume_policy:
  - every anomalous row is written verbatim (full message) to
    data/processed/<SOURCE>/logs.csv
  - ALL rows (anomalous or not) are aggregated into 1-minute
    (case, service) buckets written to
    data/processed/<SOURCE>/logs_agg_1min.csv, which is what
    build_features.py consumes - so no row is silently dropped, only
    non-anomalous raw text is not duplicated into the combined view.
"""
from __future__ import annotations

import re
import sys
import time

import numpy as np
import pandas as pd

import common

KEYWORDS = common.get_error_keywords()
STATUS_PATTERNS = common.get_status_code_patterns()
PII_PATTERNS = common.get_pii_patterns()


# Variable-masking applied before template clustering (Drain3 runs on the
# masked strings in build_log_templates.py). Order matters: specific
# patterns (UUID, IP) before the generic number mask.
MASKS = [
    (r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?Z?", "<TS>"),
    (r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "<UUID>"),
    (r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b", "<IP>"),
    (r"\b0x[0-9a-fA-F]+\b", "<HEX>"),
    (r"\b(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,}\b", "<ID>"),
    (r"(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{12,}", "<ID>"),                 # hex ids glued to words (cookie65ab3e...)
    # free-text values: key=value fields (keep the verb-like keys) and JSON string values
    (r"\b(?!(?:method|caller|level|msg|err|order|tags)=)(\w+)=[^\s,&\"]+", r"\1=<*>"),
    (r'("[A-Za-z_]+"\s*:\s*")[^"]*(")', r"\1<*>\2"),
    (r'(\\"[A-Za-z_]+\\"\s*:\s*\\")(?:(?!\\").)*(\\")', r"\1<*>\2"),
    (r"\d+(?:\.\d+)?", "<NUM>"),                                    # any remaining digits, incl. 20T05 / .67Z
]
MASKED_MAX_LEN = 300


# Spring Boot line prefix used by Train Ticket:
# "2024-01-15 21:24:06.123  INFO 1 --- [io-8080-exec-3] route.controller.RouteController : msg"
# -> "INFO route.controller.RouteController : msg"
SPRING_PREFIX = r"^\d{4}-\d\d-\d\d[ T][\d:.,]+\s+([A-Z]+)\s+\d+\s+---\s+\[[^\]]*\]\s+"


# Compiled with Python's `re` (pandas 3 string columns use Arrow's RE2, which
# has no lookarounds) and applied per string.
_SPRING_RX = re.compile(SPRING_PREFIX)
_MASK_RX = [(re.compile(p), r) for p, r in MASKS]
_WS_RX = re.compile(r"\s+")


def mask_one(msg: str) -> str:
    out = _SPRING_RX.sub(r"\1 ", msg)[:MASKED_MAX_LEN]
    for rx, repl in _MASK_RX:
        out = rx.sub(repl, out)
    return _WS_RX.sub(" ", out).strip()


def mask_messages(message: pd.Series) -> pd.Series:
    return pd.Series([mask_one(m) for m in message.fillna("").astype(str)], index=message.index, dtype=object)


def redact(message: pd.Series) -> pd.Series:
    """Mask card numbers / CVVs (keeps the field name, replaces the digits)."""
    rxs = [re.compile(p, re.I) for p in PII_PATTERNS]

    def one(m: str) -> str:
        for rx in rxs:
            m = rx.sub(r"\1[REDACTED]", m)
        return m
    return pd.Series([one(m) for m in message.fillna("").astype(str)], index=message.index, dtype=object)


def classify(level: pd.Series, error_col: pd.Series | None, message: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    level_l = level.fillna("").str.lower() if level is not None else pd.Series([""] * len(message), index=message.index)
    msg_l = message.fillna("").str.lower()
    error_flag = error_col.fillna("").astype(str).str.strip().ne("") if error_col is not None else pd.Series(False, index=message.index)

    # Structured level/error columns are frequently blank even on genuine
    # error rows (observed directly in RE2-SS/RE2-TT samples), so the
    # keyword fallback always runs alongside them rather than only when
    # structured columns are absent - this only adds recall, never a false
    # positive, since the keyword match is word-boundary-anchored (see
    # get_error_keywords/KEYWORDS: plain substrings like "500" previously
    # matched digits embedded in random hex IDs - fixed).
    kw_pattern = "|".join([r"\b" + k.replace(" ", r"\s+") + r"\b" for k in KEYWORDS])
    kw_hit = msg_l.str.contains(kw_pattern, regex=True, na=False)
    for pat in STATUS_PATTERNS:
        kw_hit |= msg_l.str.contains(pat, regex=True, na=False)

    is_error = (level_l == "error") | error_flag | kw_hit
    is_exception = msg_l.str.contains("exception", na=False)
    is_timeout = msg_l.str.contains("timeout", na=False) | msg_l.str.contains(r"timed\s+out", regex=True, na=False)
    return is_error, is_exception, is_timeout


def process_trial_logs(archive: "common.SourceArchive", case_folder: str, trial: str, logs_filename: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    buf = archive.open_member(case_folder, trial, logs_filename)
    try:
        df = pd.read_csv(buf, usecols=lambda c: c in {
            "timestamp", "container_name", "message", "level", "error", "cluster_id", "log_template"
        }, dtype=str, low_memory=False, on_bad_lines="skip")
    except Exception:
        buf.seek(0)
        df = pd.read_csv(buf, dtype=str, low_memory=False, on_bad_lines="skip")
    if df.empty or "timestamp" not in df.columns:
        return None

    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce") / 1e9  # ns -> s
    df = df.dropna(subset=["timestamp"])
    if df.empty:
        return None

    level = df["level"] if "level" in df.columns else None
    error_col = df["error"] if "error" in df.columns else None
    message = df["message"] if "message" in df.columns else pd.Series([""] * len(df), index=df.index)
    message = redact(message)
    is_error, is_exception, is_timeout = classify(level, error_col, message)

    service = df["container_name"] if "container_name" in df.columns else pd.Series(["unknown"] * len(df), index=df.index)
    log_level_out = level.fillna("") if level is not None else pd.Series([""] * len(df), index=df.index)

    # event_id/log_template come from Drain log-parsing clusters, only
    # present in RE2-OB's cluster_id/log_template columns (via
    # cluster_info.json) - null for every other source, not fabricated.
    event_id = df["cluster_id"] if "cluster_id" in df.columns else pd.Series([None] * len(df), index=df.index)
    log_template = df["log_template"] if "log_template" in df.columns else pd.Series([None] * len(df), index=df.index)

    anomalous_mask = is_error | is_exception | is_timeout
    anomalous = pd.DataFrame({
        "timestamp": df["timestamp"], "service": service, "log_level": log_level_out,
        "event_id": event_id, "log_template": log_template,
        "message": message, "is_error": is_error.astype(int), "is_exception": is_exception.astype(int),
        "is_timeout": is_timeout.astype(int),
    })[anomalous_mask.values]

    minute = (df["timestamp"] // 60 * 60).astype("int64")
    agg = pd.DataFrame({
        "minute": minute, "service": service, "is_error": is_error.astype(int),
        "is_exception": is_exception.astype(int), "is_timeout": is_timeout.astype(int),
    }).groupby(["minute", "service"], as_index=False).agg(
        log_count=("is_error", "size"), error_count=("is_error", "sum"),
        exception_count=("is_exception", "sum"), timeout_count=("is_timeout", "sum"),
    )

    # Per-minute counts of each masked message: input for Drain3 template
    # clustering (build_log_templates.py) and the log anomaly detector.
    masked = mask_messages(message)
    masked_counts = pd.DataFrame({"minute": minute, "service": service, "masked": masked}) \
        .groupby(["minute", "service", "masked"], as_index=False).size() \
        .rename(columns={"size": "count"})
    anomalous = anomalous.assign(masked=masked[anomalous_mask.values].values)
    return anomalous, agg, masked_counts


def run_source(source: str) -> dict:
    schema = common.load_schema_mappings()
    src_cfg = schema["sources"][source]
    app = src_cfg["application"]
    logs_candidates = src_cfg.get("logs_file", [])
    out_dir = f"{common.PROCESSED_DIR}/{source}"
    common.ensure_dirs(out_dir)
    anomalous_path = f"{out_dir}/logs.csv"
    agg_path = f"{out_dir}/logs_agg_1min.csv"
    masked_path = f"{out_dir}/log_masked_counts_1min.csv"

    if not logs_candidates:
        pd.DataFrame(columns=["combined_case_id", "time_window", "service", "masked", "count"]).to_csv(masked_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "timestamp", "service", "log_level", "event_id", "log_template", "message", "is_error", "is_exception", "is_timeout"]).to_csv(anomalous_path, index=False)
        pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "service", "log_count", "error_count", "exception_count", "timeout_count"]).to_csv(agg_path, index=False)
        print(f"[{source}] no logs modality - wrote empty schema files")
        return {"source": source, "application": app, "has_logs": False, "trials_ok": 0, "anomalous_rows": 0}

    trials_ok, trials_skipped, anomalous_rows = 0, [], 0
    t0 = time.time()
    first_anom, first_agg, first_masked = True, True, True
    with common.SourceArchive(source) as archive, \
         open(anomalous_path, "w", encoding="utf-8", newline="") as af, \
         open(agg_path, "w", encoding="utf-8", newline="") as gf, \
         open(masked_path, "w", encoding="utf-8", newline="") as mf:
        for case_folder, trial in archive.sorted_trials():
            files = archive.trial_files(case_folder, trial)
            logs_fn = next((c for c in logs_candidates if c in files), None)
            case_id = f"{case_folder}/{trial}"
            cid = common.combined_case_id(source, case_folder, trial)
            if logs_fn is None:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": "no logs file present"})
                continue
            try:
                result = process_trial_logs(archive, case_folder, trial, logs_fn)
            except Exception as e:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": str(e)})
                continue
            if result is None:
                trials_skipped.append({"case_folder": case_folder, "trial": trial, "reason": "empty/unparseable logs.csv"})
                continue
            anomalous, agg, masked_counts = result
            anomalous = anomalous.copy()
            anomalous.insert(0, "case_id", case_id)
            anomalous.insert(1, "combined_case_id", cid)
            anomalous.insert(2, "source_dataset", source)
            anomalous.to_csv(af, header=first_anom, index=False, mode="a", lineterminator="\n")
            first_anom = False

            agg = agg.rename(columns={"minute": "time_window"})
            agg.insert(0, "case_id", case_id)
            agg.insert(1, "combined_case_id", cid)
            agg.insert(2, "source_dataset", source)
            agg.to_csv(gf, header=first_agg, index=False, mode="a", lineterminator="\n")
            first_agg = False

            masked_counts = masked_counts.rename(columns={"minute": "time_window"})
            masked_counts.insert(0, "combined_case_id", cid)
            masked_counts.to_csv(mf, header=first_masked, index=False, mode="a", lineterminator="\n")
            first_masked = False

            anomalous_rows += len(anomalous)
            trials_ok += 1
            if trials_ok % 10 == 0:
                print(f"  [{source}] {trials_ok} trials done, {anomalous_rows} anomalous rows so far ({time.time()-t0:.1f}s)", flush=True)

    elapsed = time.time() - t0
    summary = {
        "source": source, "application": app, "has_logs": True, "trials_ok": trials_ok,
        "trials_skipped": len(trials_skipped), "skipped_detail": trials_skipped,
        "anomalous_rows_kept": anomalous_rows, "elapsed_sec": round(elapsed, 1),
    }
    print(f"[{source}] trials_ok={trials_ok} skipped={len(trials_skipped)} anomalous_rows={anomalous_rows} ({elapsed:.1f}s)")
    return summary


if __name__ == "__main__":
    sources = sys.argv[1:] or common.SOURCES
    summaries = [run_source(s) for s in sources]
    common.write_source_summaries(f"{common.REPORTS_DIR}/load_logs_summary.json", summaries)
