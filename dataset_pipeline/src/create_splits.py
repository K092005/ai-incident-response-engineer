"""Phase 5: case-level train/val/test split manifest.

Splits at the CASE level (combined_case_id), never at the row/window level,
so no window from one case can leak into a different split. Stratified by
(source_dataset, fault_type) per preprocessing.yaml split_policy, so every
split sees every source and fault type it can (a stratum with fewer than
min_cases_per_stratum_for_split cases goes entirely to train, with that
documented rather than forced into a technically-stratified-but-meaningless
split of 1-2 cases).

Writes data/evaluation/{train,val,test}_cases.csv (one combined_case_id per
row, with its source_dataset/fault_type/application for convenience) and
reports/split_summary.json.
"""
from __future__ import annotations

import random

import pandas as pd

import common


def main():
    cfg = common.load_preprocessing_config()["split_policy"]
    ratios = cfg["ratios"]
    min_n = cfg["min_cases_per_stratum_for_split"]
    rng = random.Random(cfg["random_seed"])

    labels = pd.read_csv(f"{common.COMBINED_DIR}/combined_labels.csv")
    labels["stratum"] = labels["source_dataset"] + "::" + labels["fault_type"]

    split_assignment = {}
    stratum_notes = []
    for stratum, group in labels.groupby("stratum"):
        case_ids = group["combined_case_id"].tolist()
        rng.shuffle(case_ids)
        n = len(case_ids)
        if n < min_n:
            for cid in case_ids:
                split_assignment[cid] = "train"
            stratum_notes.append({"stratum": stratum, "n_cases": n, "action": f"too few cases for a 3-way split (< {min_n}) - all assigned to train"})
            continue
        n_train = round(n * ratios["train"])
        n_val = round(n * ratios["val"])
        n_train = min(n_train, n - 2)  # guarantee >=1 val and >=1 test when n>=min_n
        n_val = max(1, min(n_val, n - n_train - 1))
        n_test = n - n_train - n_val
        for cid in case_ids[:n_train]:
            split_assignment[cid] = "train"
        for cid in case_ids[n_train:n_train + n_val]:
            split_assignment[cid] = "val"
        for cid in case_ids[n_train + n_val:]:
            split_assignment[cid] = "test"
        stratum_notes.append({"stratum": stratum, "n_cases": n, "train": n_train, "val": n_val, "test": n_test})

    labels["split"] = labels["combined_case_id"].map(split_assignment)

    common.ensure_dirs(common.EVAL_DIR)
    cols = ["combined_case_id", "case_id", "source_dataset", "application", "fault_type", "root_cause_service"]
    for split in ("train", "val", "test"):
        subset = labels[labels["split"] == split][cols]
        subset.to_csv(f"{common.EVAL_DIR}/{split}_cases.csv", index=False)

    summary = {
        "total_cases": len(labels),
        "split_counts": labels["split"].value_counts().to_dict(),
        "strata": stratum_notes,
    }
    common.write_json(f"{common.REPORTS_DIR}/split_summary.json", summary)
    print(f"Split {len(labels)} cases: {summary['split_counts']}")
    print(f"{sum(1 for s in stratum_notes if 'action' in s)} of {len(stratum_notes)} strata were too small to split (all->train)")


if __name__ == "__main__":
    main()
