"""Phase 1: archive inspection -> reports/dataset_inventory.csv and
reports/modality_availability.csv.

Unlike a first-trial sample, this walks EVERY trial in every archive to
report exact per-modality trial counts (some archives are inconsistent
trial-to-trial - e.g. RE3-SS has traces.csv in only 13 of its 30 trials,
and several of those are near-empty; see the notes column).
"""
from __future__ import annotations

import csv

import common

APP_OF = {"OB": "online-boutique", "SS": "sock-shop", "TT": "train-ticket"}


def run():
    schema = common.load_schema_mappings()
    inventory_rows = []
    modality_rows = []

    for source in common.SOURCES:
        gen, app_code = source.split("-")
        app = APP_OF[app_code]
        src_cfg = schema["sources"][source]
        logs_candidates = src_cfg.get("logs_file", [])
        traces_candidates = src_cfg.get("traces_file", [])
        has_root_cause_cfg = src_cfg.get("has_root_cause_txt", False)

        with common.SourceArchive(source) as archive:
            trials = archive.sorted_trials()
            n_trials = len(trials)
            fault_codes = set()
            n_with_logs = n_with_traces = n_with_root_cause = n_with_cluster_info = 0
            for case_folder, trial in trials:
                _, fault_code = common.parse_case_folder(case_folder)
                fault_codes.add(fault_code)
                files = archive.trial_files(case_folder, trial)
                if any(c in files for c in logs_candidates):
                    n_with_logs += 1
                if any(c in files for c in traces_candidates):
                    n_with_traces += 1
                if "root_cause.txt" in files:
                    n_with_root_cause += 1
                if "cluster_info.json" in files:
                    n_with_cluster_info += 1

        inventory_rows.append({
            "source_dataset": source, "generation": gen, "application": app,
            "num_case_folders": len(set(cf for cf, _ in trials)), "num_trials": n_trials,
            "trials_with_logs": n_with_logs, "trials_with_traces": n_with_traces,
            "trials_with_root_cause_txt": n_with_root_cause, "trials_with_cluster_info_json": n_with_cluster_info,
            "fault_codes_seen": ";".join(sorted(fault_codes)),
            "notes": "traces.csv present but only in a subset of trials, several near-empty" if source == "RE3-SS" else "",
        })
        modality_rows.append({
            "source_dataset": source,
            "has_metrics": True,
            "has_logs": n_with_logs > 0, "logs_coverage": f"{n_with_logs}/{n_trials}",
            "has_traces": n_with_traces > 0, "traces_coverage": f"{n_with_traces}/{n_trials}",
            "has_dependency_derivable": n_with_traces > 0,
            "has_root_cause_label": n_with_root_cause > 0, "root_cause_label_coverage": f"{n_with_root_cause}/{n_trials}",
            "has_fault_injection_ground_truth": True,
            "ground_truth_source": "folder_name+inject_time.txt" + ("+root_cause.txt" if has_root_cause_cfg else ""),
        })
        print(f"[{source}] {n_trials} trials, logs={n_with_logs}, traces={n_with_traces}, root_cause_txt={n_with_root_cause}")

    common.ensure_dirs(common.REPORTS_DIR)
    with open(f"{common.REPORTS_DIR}/dataset_inventory.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(inventory_rows[0].keys()))
        w.writeheader()
        w.writerows(inventory_rows)
    with open(f"{common.REPORTS_DIR}/modality_availability.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(modality_rows[0].keys()))
        w.writeheader()
        w.writerows(modality_rows)
    print(f"\nTotal trials: {sum(r['num_trials'] for r in inventory_rows)}")


if __name__ == "__main__":
    run()
