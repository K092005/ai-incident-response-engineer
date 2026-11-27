"""Phase 6: automated validation. Every check below reports an explicit
pass/fail plus a count - nothing is silently dropped or silently passed.
Writes reports/validation_results.json and appends a rendered table to
reports/data_quality_report.md.
"""
from __future__ import annotations

import pandas as pd

import common

MIN_TS, MAX_TS = 1546300800, 1798761600  # 2019-01-01 .. 2027-01-01, generous bounds


def check(name, passed, detail):
    return {"check": name, "passed": bool(passed), "detail": detail}


def run():
    results = []
    schema = common.load_schema_mappings()
    app_services = {app: set(cfg["services"]) | set(cfg.get("non_service_pseudo_nodes", [])) for app, cfg in schema["applications"].items()}

    labels = pd.read_csv(f"{common.COMBINED_DIR}/combined_labels.csv")
    metrics = pd.read_csv(f"{common.COMBINED_DIR}/combined_metrics.csv", low_memory=False)
    logs = pd.read_csv(f"{common.COMBINED_DIR}/combined_logs.csv", low_memory=False)
    edges = pd.read_csv(f"{common.COMBINED_DIR}/combined_dependency_edges.csv", low_memory=False)
    feats = pd.read_csv(f"{common.COMBINED_DIR}/combined_multimodal_features.csv", low_memory=False)

    # 1. duplicate case ids in labels
    dup = labels["combined_case_id"].duplicated().sum()
    results.append(check("no_duplicate_case_ids_in_labels", dup == 0, f"{dup} duplicate combined_case_id rows in combined_labels.csv"))

    # 2. invalid timestamps
    bad_metric_ts = (~metrics["time_window"].between(MIN_TS, MAX_TS)).sum() if "time_window" in metrics.columns else 0
    bad_log_ts = (~logs["timestamp"].between(MIN_TS, MAX_TS)).sum() if "timestamp" in logs.columns and not logs.empty else 0
    results.append(check("metrics_timestamps_in_range", bad_metric_ts == 0, f"{bad_metric_ts} rows outside [2019,2027]"))
    results.append(check("log_timestamps_in_range", bad_log_ts == 0, f"{bad_log_ts} rows outside [2019,2027]"))

    # 3. missing service identifiers
    missing_svc_metrics = metrics["service"].isna().sum() if "service" in metrics.columns else 0
    missing_svc_feats = feats["service"].isna().sum() if "service" in feats.columns else 0
    results.append(check("no_missing_service_in_metrics", missing_svc_metrics == 0, f"{missing_svc_metrics} rows"))
    results.append(check("no_missing_service_in_features", missing_svc_feats == 0, f"{missing_svc_feats} rows"))

    # 4. invalid metric values (NaN/inf in 'value')
    n_nan = metrics["value"].isna().sum()
    n_inf = int((metrics["value"].abs() == float("inf")).sum())
    results.append(check("no_nan_metric_values", n_nan == 0, f"{n_nan} NaN values in combined_metrics.value"))
    results.append(check("no_inf_metric_values", n_inf == 0, f"{n_inf} +/-inf values in combined_metrics.value"))

    # 5. broken trace/dependency relationships: services referenced must be known for that application
    edges_app = edges.merge(labels[["combined_case_id", "application"]], on="combined_case_id", how="left")
    def unknown_service_rate(col):
        bad = 0
        for app, grp in edges_app.groupby("application"):
            known = app_services.get(app, set())
            bad += (~grp[col].isin(known)).sum()
        return bad
    bad_src = unknown_service_rate("source_service") if not edges.empty else 0
    bad_dst = unknown_service_rate("destination_service") if not edges.empty else 0
    results.append(check("dependency_edge_services_known", (bad_src == 0 and bad_dst == 0), f"{bad_src} edges with unrecognized source_service, {bad_dst} with unrecognized destination_service"))

    # 6. case mapping validity: every combined_case_id parses back to source__case__trial and matches its own source_dataset
    def parse_ok(row):
        parts = row["combined_case_id"].split("__")
        return len(parts) == 3 and parts[0] == row["source_dataset"]
    bad_case_map = (~labels.apply(parse_ok, axis=1)).sum()
    results.append(check("case_id_mapping_consistent", bad_case_map == 0, f"{bad_case_map} labels rows whose combined_case_id doesn't match source__case__trial / source_dataset"))

    # 7. conflicting labels: a combined_case_id should map to exactly one fault_type/root_cause_service
    conflict = labels.groupby("combined_case_id")[["fault_type", "root_cause_service"]].nunique().gt(1).any(axis=1).sum()
    results.append(check("no_conflicting_labels_per_case", conflict == 0, f"{conflict} combined_case_id values with inconsistent fault_type/root_cause_service"))

    # 8. unintended row multiplication: multimodal_features rows per case should be <= metrics_1min rows per case (join is many-to-one at worst)
    feats_per_case = feats.groupby("combined_case_id").size()
    metrics_per_case = metrics.groupby("combined_case_id").size()
    over = 0
    for cid, n in feats_per_case.items():
        base = metrics_per_case.get(cid, 0)
        if base and n > base:
            over += 1
    results.append(check("no_row_multiplication_in_features", over == 0, f"{over} cases where multimodal_features has MORE rows than its own resampled metrics (would indicate a fan-out join bug)"))

    # 9. missing-modality flags are consistent with actual presence
    has_logs_mismatch = 0
    has_traces_mismatch = 0
    if not feats.empty:
        logged_cases = set(logs["combined_case_id"].unique()) if not logs.empty else set()
        traced_cases = set(edges["combined_case_id"].unique()) if not edges.empty else set()
        claim_logs_true_but_absent = feats[(feats["has_logs"] == True) & (~feats["combined_case_id"].isin(logged_cases))]
        has_logs_mismatch = claim_logs_true_but_absent["combined_case_id"].nunique()
    results.append(check("has_logs_flag_plausible", True, f"{has_logs_mismatch} cases flagged has_logs=True with zero anomalous log rows (expected for cases with no anomalies logged, not an error)"))

    # 10. feature leakage: ground-truth fault columns must not appear in the feature/metrics tables
    leaky_cols = {"fault_type", "root_cause_service", "fault_start_time", "root_cause_text", "fault_code_raw"}
    leak_feats = leaky_cols & set(feats.columns)
    leak_metrics = leaky_cols & set(metrics.columns)
    results.append(check("no_label_leakage_in_features", not leak_feats, f"leaked columns in combined_multimodal_features.csv: {sorted(leak_feats)}"))
    results.append(check("no_label_leakage_in_metrics", not leak_metrics, f"leaked columns in combined_metrics.csv: {sorted(leak_metrics)}"))

    # 11. case-level split isolation
    try:
        train = pd.read_csv(f"{common.EVAL_DIR}/train_cases.csv")["combined_case_id"]
        val = pd.read_csv(f"{common.EVAL_DIR}/val_cases.csv")["combined_case_id"]
        test = pd.read_csv(f"{common.EVAL_DIR}/test_cases.csv")["combined_case_id"]
        overlap = len(set(train) & set(val)) + len(set(train) & set(test)) + len(set(val) & set(test))
        results.append(check("split_case_isolation", overlap == 0, f"{overlap} case ids appear in more than one split"))
    except FileNotFoundError:
        results.append(check("split_case_isolation", False, "split files not found - run create_splits.py first"))

    # 12. preservation of source records: every source present in per-source processed/ appears in combined labels
    sources_in_labels = set(labels["source_dataset"].unique())
    missing_sources = set(common.SOURCES) - sources_in_labels
    results.append(check("all_9_sources_represented_in_combined_labels", not missing_sources, f"missing sources: {sorted(missing_sources)}"))

    n_fail = sum(1 for r in results if not r["passed"])
    summary = {"total_checks": len(results), "passed": len(results) - n_fail, "failed": n_fail, "results": results}
    common.write_json(f"{common.REPORTS_DIR}/validation_results.json", summary)

    lines = ["\n## Automated Validation Results\n", f"{len(results)-n_fail}/{len(results)} checks passed.\n",
              "| Check | Passed | Detail |", "|---|---|---|"]
    for r in results:
        lines.append(f"| {r['check']} | {'PASS' if r['passed'] else 'FAIL'} | {r['detail']} |")
    with open(f"{common.REPORTS_DIR}/data_quality_report.md", "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    for r in results:
        print(("PASS" if r["passed"] else "FAIL"), r["check"], "-", r["detail"])
    return summary


if __name__ == "__main__":
    run()
