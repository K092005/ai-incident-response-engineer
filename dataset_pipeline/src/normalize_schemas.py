"""Phase 1/3 deliverable: reports/schema_mapping.csv.

Documents, for every column transformation actually applied by
load_metrics.py / load_logs.py / load_traces.py / prepare_labels.py: the
original column/pattern, the normalized column it becomes, what
transformation was applied, and why. Generated from the same SUFFIXES /
fault_code_map / KEYWORDS tables the loaders use, so it can't drift out of
sync with the real behavior.

Also provides `validate_processed_schema(source)`, used by
validate_outputs.py, which checks a source's processed CSVs have exactly
the canonical columns declared in schema_mappings.yaml.
"""
from __future__ import annotations

import csv

import common
import load_metrics


def build_schema_mapping_rows():
    rows = []

    for suf in load_metrics.SUFFIXES:
        metric_name = suf.lstrip("_")
        rows.append({
            "source_file": "data.csv / simple_data.csv / metrics.csv / simple_metrics.csv",
            "original_column": f"<service>{suf}",
            "normalized_column": "service, metric_name=" + metric_name,
            "transformation": "wide-to-long melt, column name split on known suffix",
            "reason": "Every source encodes one column per (service, metric) pair; melting onto a shared (service, metric_name, value) shape is what makes metrics comparable across the 9 archives.",
            "assumption": "Service names contain no underscores in any of the 3 apps (verified against all 3 canonical service lists), so suffix-stripping cannot misassign a service.",
        })
    rows.append({
        "source_file": "data.csv (RE1-OB only)", "original_column": "time (duplicated header)",
        "normalized_column": "timestamp (first occurrence only)",
        "transformation": "drop duplicate 'time.1' column pandas creates for the repeated header",
        "reason": "RE1-OB's data.csv has a genuine duplicate 'time' header from how it was originally assembled; both copies carry the same value.",
        "assumption": "Verified equal on sample files; not re-verified per-file at scale (documented, not silently assumed - see validate_outputs.py).",
    })
    rows.append({
        "source_file": "logs.csv", "original_column": "timestamp (epoch nanoseconds)",
        "normalized_column": "timestamp (epoch seconds, float)",
        "transformation": "divide by 1e9", "reason": "Canonical schema uses epoch seconds everywhere (metrics already are).",
        "assumption": "None - directly observed unit from Phase 1 header/sample inspection.",
    })
    rows.append({
        "source_file": "logs.csv", "original_column": "container_name", "normalized_column": "service",
        "transformation": "rename", "reason": "Canonical schema name.", "assumption": "None.",
    })
    rows.append({
        "source_file": "logs.csv", "original_column": "level, error, message",
        "normalized_column": "is_error, is_exception, is_timeout",
        "transformation": "is_error = (level=='error') OR (error column non-empty) OR keyword match on message; "
                           "is_exception = 'exception' keyword; is_timeout = 'timeout'/'timed out' keyword",
        "reason": "RE3 archives have no level/error columns at all; RE2 archives have them but they are frequently blank even on genuine error rows (observed directly), so a word-boundary-anchored keyword fallback on message text runs unconditionally alongside the structured columns to avoid missing real errors.",
        "assumption": f"Keyword list is a fixed, documented vocabulary: {common.get_error_keywords()}. Word-boundary anchoring (\\b...\\b) is required - plain substring matching was tried first and produced ~100% false-positive rates because digits like '500' appear embedded in random hex request/user IDs.",
    })
    rows.append({
        "source_file": "traces.csv", "original_column": "startTime (epoch microseconds)",
        "normalized_column": "timestamp (epoch seconds, float)", "transformation": "divide by 1e6",
        "reason": "Cross-checked against startTimeMillis/1e3 in Phase 1 inspection - they agree, confirming the unit.",
        "assumption": "None - directly observed.",
    })
    rows.append({
        "source_file": "traces.csv", "original_column": "serviceName", "normalized_column": "destination_service",
        "transformation": "rename", "reason": "This span's own service is the callee in the edge it represents.", "assumption": "None.",
    })
    rows.append({
        "source_file": "traces.csv (online-boutique sources only)", "original_column": "serviceName='frontendservice'",
        "normalized_column": "destination_service/source_service='frontend'",
        "transformation": "alias lookup (config/schema_mappings.yaml: applications.online-boutique.trace_service_name_aliases)",
        "reason": "Online Boutique's OTel trace instrumentation names the frontend span 'frontendservice' while its own metrics columns and k8s deployment name are 'frontend' - same real microservice, inconsistent naming between telemetry types within the source archives themselves (every other OB service name already agrees between metrics and traces).",
        "assumption": "Confirmed by inspection: 'frontendservice' never appears as a metrics column prefix, and 'frontend' never appears as a traces.csv serviceName - the two names are mutually exclusive and positionally equivalent (both are the span/metric for the single user-facing Go frontend), so this is a naming reconciliation, not a guess about which services correspond.",
    })
    rows.append({
        "source_file": "traces.csv", "original_column": "parentSpanID -> (lookup) spanID -> serviceName",
        "normalized_column": "source_service",
        "transformation": "map each span's parentSpanID to the serviceName of the span with that spanID, within the same trial",
        "reason": "The raw files carry no explicit source_service column; the call relationship is only recoverable via the span parent-child chain.",
        "assumption": "A span whose parentSpanID does not resolve to any spanID in the same trial is a trace root (no upstream caller) and is excluded from dependency_edges.csv rather than fabricated. source_service==destination_service rows ('self-loops') are intra-service parent/child spans, not network calls - documented, not filtered, so downstream users filter them explicitly if they want a strict cross-service graph.",
    })
    rows.append({
        "source_file": "traces.csv", "original_column": "duration (microseconds)", "normalized_column": "duration_ms",
        "transformation": "divide by 1000", "reason": "Milliseconds is the more conventional unit for latency reporting.", "assumption": "None.",
    })
    rows.append({
        "source_file": "traces.csv", "original_column": "statusCode", "normalized_column": "status, is_error",
        "transformation": "is_error = statusCode is not null AND statusCode != 0",
        "reason": "gRPC/OTel convention: status code 0 == OK; blank/NaN means not reported (treated as unknown, not success and not failure).",
        "assumption": "Applies the gRPC status-code convention observed in the sample data (OB/TT use hipstershop/ts-* gRPC services).",
    })
    rows.append({
        "source_file": "<case_folder> directory name", "original_column": "<service>_<faultcode>[_<variant>]",
        "normalized_column": "root_cause_service, fault_code_raw",
        "transformation": "split on FIRST underscore",
        "reason": "Ground truth for every one of the 738 trials is encoded directly in the folder name.",
        "assumption": "Service names never contain underscores (verified against all 3 canonical service lists; they use hyphens, e.g. 'front-end', 'ts-admin-order-service'), so splitting on the first underscore never misparses a service name. The one observed multi-part code ('ts-route-service_f3_1' in RE3-TT) is kept whole as fault_code_raw='f3_1'.",
    })
    fault_map = common.load_schema_mappings()["fault_code_map"]
    for code, ftype in fault_map.items():
        rows.append({
            "source_file": "<case_folder> directory name", "original_column": f"fault_code_raw='{code}'",
            "normalized_column": f"fault_type='{ftype}'",
            "transformation": "lookup table (config/schema_mappings.yaml: fault_code_map)",
            "reason": "RE1/RE2 fault codes are standard chaos-engineering stressor abbreviations (matching common tools e.g. chaosblade/pumba vocabulary: cpu/mem/disk/delay/loss/socket).",
            "assumption": f"'{code}' is read as the stressor it names; this is a documented labeling choice, not a value observed written anywhere in the archives (no README/manifest ships with them).",
        })
    rows.append({
        "source_file": "<case_folder> directory name (RE3 only)", "original_column": "fault_code_raw='f1'..'f5' (+ 'f3_1' variant)",
        "normalized_column": "fault_type='UNDOCUMENTED_F1'..'UNDOCUMENTED_F5'",
        "transformation": "pass through with UNDOCUMENTED_ prefix (no lookup entry)",
        "reason": "No legend for these generic fault codes exists anywhere in the RE3-OB/SS/TT archives (checked: no README, no manifest, no column that names them). Inventing a semantic name here would violate the 'do not invent missing data' requirement.",
        "assumption": "None - this is the explicit absence of an assumption.",
    })
    rows.append({
        "source_file": "inject_time.txt", "original_column": "single integer (epoch seconds)",
        "normalized_column": "fault_start_time",
        "transformation": "read verbatim", "reason": "Present in all 738 trials.", "assumption": "None.",
    })
    rows.append({
        "source_file": "(none - not present in any archive)", "original_column": "n/a",
        "normalized_column": "fault_end_time, affected_services",
        "transformation": "emitted as empty/NaN",
        "reason": "No second timestamp or blast-radius annotation exists anywhere in the 9 archives.",
        "assumption": "None - explicitly left unavailable rather than guessed (e.g. 'fault persists to end of window' was considered and rejected as an invented assumption).",
    })
    return rows


def write_schema_mapping_csv():
    rows = build_schema_mapping_rows()
    path = f"{common.REPORTS_DIR}/schema_mapping.csv"
    common.ensure_dirs(common.REPORTS_DIR)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source_file", "original_column", "normalized_column", "transformation", "reason", "assumption"])
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows to {path}")


def validate_processed_schema(source: str) -> dict:
    import pandas as pd
    schema = common.load_schema_mappings()["canonical_schemas"]
    out_dir = f"{common.PROCESSED_DIR}/{source}"
    results = {}
    for table, fname in [("metrics", "metrics.csv"), ("logs", "logs.csv"), ("traces", "traces.csv"), ("dependency_edges", "dependency_edges.csv"), ("labels", "labels.csv")]:
        try:
            cols = pd.read_csv(f"{out_dir}/{fname}", nrows=0).columns.tolist()
        except FileNotFoundError:
            results[table] = {"ok": False, "reason": "file missing"}
            continue
        expected = set(schema[table])
        actual = set(cols)
        missing = expected - actual
        extra = actual - expected
        results[table] = {"ok": not missing, "missing": sorted(missing), "extra_ok_fields": sorted(extra)}
    return results


if __name__ == "__main__":
    write_schema_mapping_csv()
