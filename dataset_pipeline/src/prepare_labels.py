"""Phase 2/3: ground-truth label extraction.

Ground truth for every trial comes from its folder name
('<service>_<faultcode>') plus inject_time.txt (fault injection Unix
timestamp), which are present for all 738 trials across all 9 archives - no
case is missing fault_type/root_cause_service/fault_start_time. RE3-SS
additionally ships root_cause.txt (one raw anomalous log line implicated as
evidence) for some trials; that text is preserved verbatim as auxiliary
evidence, not parsed into a structured field, since it is free text, not a
label.

fault_end_time and affected_services are NOT derivable from the source
archives (no second timestamp or blast-radius annotation exists anywhere in
the 9 zips) and are therefore emitted as empty/NaN rather than guessed -
per the "do not invent missing data" rule.

Writes data/processed/<SOURCE>/labels.csv per source and
reports/labels_summary.json.
"""
from __future__ import annotations

import sys

import pandas as pd

import common


def run_source(source: str) -> dict:
    schema = common.load_schema_mappings()
    app = schema["sources"][source]["application"]
    rows = []
    with common.SourceArchive(source) as archive:
        has_root_cause = schema["sources"][source].get("has_root_cause_txt", False)
        for case_folder, trial in archive.sorted_trials():
            service_raw, fault_code = common.parse_case_folder(case_folder)
            case_id = f"{case_folder}/{trial}"
            cid = common.combined_case_id(source, case_folder, trial)
            inject_time = None
            if archive.member_exists(case_folder, trial, "inject_time.txt"):
                txt = archive.read_text_member(case_folder, trial, "inject_time.txt").strip()
                try:
                    inject_time = int(txt)
                except ValueError:
                    inject_time = None
            root_cause_text = None
            if has_root_cause and archive.member_exists(case_folder, trial, "root_cause.txt"):
                root_cause_text = archive.read_text_member(case_folder, trial, "root_cause.txt").strip()

            files = archive.trial_files(case_folder, trial)
            has_logs_trial = "logs.csv" in files
            has_traces_trial = "traces.csv" in files

            rows.append({
                "case_id": case_id,
                "combined_case_id": cid,
                "source_dataset": source,
                "application": app,
                "fault_type": common.fault_code_to_type(fault_code),
                "fault_code_raw": fault_code,
                "root_cause_service": service_raw,
                "fault_start_time": inject_time,
                "fault_end_time": None,       # not derivable from source archives - see module docstring
                "affected_services": None,    # not derivable from source archives - see module docstring
                "has_metrics": True,
                "has_logs": has_logs_trial,
                "has_traces": has_traces_trial,
                "has_root_cause_text": root_cause_text is not None,
                "root_cause_text": root_cause_text,
            })

    df = pd.DataFrame(rows)
    out_path = f"{common.PROCESSED_DIR}/{source}/labels.csv"
    common.ensure_dirs(f"{common.PROCESSED_DIR}/{source}")
    df.to_csv(out_path, index=False)
    summary = {
        "source": source, "application": app, "num_cases": len(df),
        "fault_types": sorted(df["fault_type"].unique().tolist()),
        "root_cause_services": sorted(df["root_cause_service"].unique().tolist()),
        "missing_inject_time": int(df["fault_start_time"].isna().sum()),
        "with_root_cause_text": int(df["has_root_cause_text"].sum()),
    }
    print(f"[{source}] {len(df)} labeled cases, fault_types={summary['fault_types']}")
    return summary


if __name__ == "__main__":
    sources = sys.argv[1:] or common.SOURCES
    summaries = [run_source(s) for s in sources]
    common.write_json(f"{common.REPORTS_DIR}/labels_summary.json", summaries)
