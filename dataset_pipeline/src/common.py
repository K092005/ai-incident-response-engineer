"""Shared utilities for the AI Incident Response Engineer dataset pipeline.

Not one of the files explicitly named in the project brief's directory
layout, but factored out because every src/*.py script in that layout needs
the same handful of primitives (zip streaming, config loading, fault-code
parsing, case identity). Documented in README.md.

Design choice: scripts read directly from the original .zip archives via
Python's zipfile streaming API rather than first extracting ~40GB to
data/raw/. This never modifies the source zips, avoids ~40GB of duplicate
disk usage, and is faster; full provenance is kept via source_dataset /
case_id / trial columns on every output row instead of directory structure.
See reports/data_quality_report.md "On data/raw/" for the full rationale.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from dataclasses import dataclass
from functools import lru_cache

import yaml

PIPELINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(PIPELINE_ROOT, "config")
DATA_DIR = os.path.join(PIPELINE_ROOT, "data")
RAW_DIR = os.path.join(DATA_DIR, "raw")
PROCESSED_DIR = os.path.join(DATA_DIR, "processed")
COMBINED_DIR = os.path.join(DATA_DIR, "combined")
EVAL_DIR = os.path.join(DATA_DIR, "evaluation")
REPORTS_DIR = os.path.join(PIPELINE_ROOT, "reports")

# RCAEval archives. Default locations are relative to the repository root
# (RE1/RE3 in LS/, RE2 at the top level, as downloaded for this project);
# AIOPS_RAW_DIR=<folder> makes every archive be looked up in one folder instead.
REPO_ROOT = os.path.dirname(PIPELINE_ROOT)
_RAW_OVERRIDE = os.environ.get("AIOPS_RAW_DIR")


def _archive(name: str, default_dir: str) -> str:
    return os.path.join(_RAW_OVERRIDE or default_dir, f"{name}.zip")


_LS = os.path.join(REPO_ROOT, "LS")
ARCHIVE_PATHS = {
    "RE1-OB": _archive("RE1-OB", _LS),
    "RE1-SS": _archive("RE1-SS", _LS),
    "RE1-TT": _archive("RE1-TT", _LS),
    "RE3-OB": _archive("RE3-OB", _LS),
    "RE3-SS": _archive("RE3-SS", _LS),
    "RE3-TT": _archive("RE3-TT", _LS),
    "RE2-OB": _archive("RE2-OB", REPO_ROOT),
    "RE2-SS": _archive("RE2-SS", REPO_ROOT),
    "RE2-TT": _archive("RE2-TT", REPO_ROOT),
}

SOURCES = list(ARCHIVE_PATHS.keys())


@lru_cache(maxsize=1)
def load_schema_mappings() -> dict:
    with open(os.path.join(CONFIG_DIR, "schema_mappings.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=1)
def load_preprocessing_config() -> dict:
    with open(os.path.join(CONFIG_DIR, "preprocessing.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def fault_code_to_type(fault_code_raw: str) -> str:
    mapping = load_schema_mappings()["fault_code_map"]
    return mapping.get(fault_code_raw, f"UNDOCUMENTED_{fault_code_raw.upper()}")


def parse_case_folder(case_folder: str) -> tuple[str, str]:
    """'<service>_<faultcode>' -> (service, fault_code_raw). Service names in
    all three apps never contain underscores (only hyphens), so splitting on
    the FIRST underscore is safe and correctly handles multi-part fault
    codes like 'f3_1' seen once in RE3-TT."""
    service, _, fault_code = case_folder.partition("_")
    return service, fault_code


def combined_case_id(source: str, case_folder: str, trial: str) -> str:
    return f"{source}__{case_folder}__{trial}"


def get_error_keywords() -> list[str]:
    return [k.lower() for k in load_preprocessing_config()["log_volume_policy"]["error_detection_heuristic"]["keywords"]]


def get_status_code_patterns() -> list[str]:
    return load_preprocessing_config()["log_volume_policy"]["error_detection_heuristic"].get("status_code_patterns", [])


def get_pii_patterns() -> list[str]:
    return load_preprocessing_config()["log_volume_policy"].get("pii_redaction", {}).get("patterns", [])


class SourceArchive:
    """Opens one source .zip once and exposes its trials. Use as a context
    manager so the underlying ZipFile handle is shared across many reads
    instead of reopening the (sometimes multi-GB) file per trial."""

    def __init__(self, source: str):
        self.source = source
        self.path = ARCHIVE_PATHS[source]
        self._zf: zipfile.ZipFile | None = None
        self._names: list[str] | None = None

    def __enter__(self):
        self._zf = zipfile.ZipFile(self.path)
        self._names = self._zf.namelist()
        return self

    def __exit__(self, *exc):
        if self._zf is not None:
            self._zf.close()

    def trials(self):
        """Yield (case_folder, trial) for every trial folder in this archive,
        in a stable sorted order."""
        seen = set()
        prefix_len = len(self.source) + 1
        for n in self._names:
            parts = n[prefix_len:].split("/")
            if len(parts) >= 3 and parts[2]:
                key = (parts[0], parts[1])
                if key not in seen:
                    seen.add(key)
                    yield key
        # ensure deterministic order for reproducible outputs
        for key in sorted(seen):
            pass

    def sorted_trials(self):
        return sorted(set(self.trials()))

    def trial_files(self, case_folder: str, trial: str) -> set[str]:
        prefix = f"{self.source}/{case_folder}/{trial}/"
        out = set()
        for n in self._names:
            if n.startswith(prefix):
                rest = n[len(prefix):]
                if rest and "/" not in rest:
                    out.add(rest)
        return out

    def open_member(self, case_folder: str, trial: str, filename: str) -> io.BytesIO:
        full = f"{self.source}/{case_folder}/{trial}/{filename}"
        with self._zf.open(full) as f:
            return io.BytesIO(f.read())

    def read_text_member(self, case_folder: str, trial: str, filename: str) -> str:
        return self.open_member(case_folder, trial, filename).read().decode("utf-8", errors="replace")

    def member_exists(self, case_folder: str, trial: str, filename: str) -> bool:
        full = f"{self.source}/{case_folder}/{trial}/{filename}"
        return full in self._names

    def pick_metrics_file(self, case_folder: str, trial: str) -> str | None:
        policy = load_preprocessing_config()["metrics_source_policy"]["fallback_order"]
        for candidate in policy:
            if self.member_exists(case_folder, trial, candidate):
                return candidate
        return None


def ensure_dirs(*dirs):
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def resample_metrics_1min(csv_path: str, chunksize: int = 2_000_000):
    """Stream a (possibly large) full-resolution long-format metrics.csv and
    return it resampled to 1-minute (case, service, metric) buckets via a
    correctly-weighted running mean (partial means are combined using their
    counts, not simply averaged again). Used so the combined, cross-source
    views stay a tractable size instead of concatenating 130M+ raw rows -
    see preprocessing.yaml and reports/data_quality_report.md for the
    rationale."""
    import pandas as pd

    partials = []
    for chunk in pd.read_csv(csv_path, chunksize=chunksize):
        chunk["time_window"] = (chunk["timestamp"] // 60 * 60).astype("int64")
        g = chunk.groupby(
            ["case_id", "combined_case_id", "source_dataset", "time_window", "service", "metric_name"],
            as_index=False,
        )["value"].agg(["mean", "count"])
        partials.append(g)
    if not partials:
        return pd.DataFrame(columns=["case_id", "combined_case_id", "source_dataset", "time_window", "service", "metric_name", "value"])
    allg = pd.concat(partials, ignore_index=True)
    allg["weighted"] = allg["mean"] * allg["count"]
    final = allg.groupby(
        ["case_id", "combined_case_id", "source_dataset", "time_window", "service", "metric_name"], as_index=False
    ).agg(weighted_sum=("weighted", "sum"), total_count=("count", "sum"))
    final["value"] = final["weighted_sum"] / final["total_count"]
    return final[["case_id", "combined_case_id", "source_dataset", "time_window", "service", "metric_name", "value"]]


def write_source_summaries(path: str, summaries: list[dict]):
    """Per-source stage summaries: merge by `source` with what is already on
    disk, so re-running a stage for a subset of sources keeps the others."""
    existing = []
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                existing = json.load(f)
        except (OSError, json.JSONDecodeError):
            existing = []
    new_sources = {s.get("source") for s in summaries}
    merged = [s for s in existing if isinstance(s, dict) and s.get("source") not in new_sources] + summaries
    order = {src: i for i, src in enumerate(SOURCES)}
    merged.sort(key=lambda s: order.get(s.get("source"), 99))
    write_json(path, merged)


def write_json(path: str, obj):
    ensure_dirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=str)
