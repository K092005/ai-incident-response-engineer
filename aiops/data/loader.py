"""Read-only access to one case's telemetry from the per-case store.

`load_case` NEVER returns ground truth (fault type, root cause, injection
time); that lives in aiops.data.labels and is only imported by evaluation and
training code.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache

import pandas as pd

from aiops import config
from aiops.data.harmonize import CANONICAL_METRICS


@dataclass
class CaseData:
    case_id: str
    meta: dict
    metrics: pd.DataFrame                 # 10 s: timestamp, service, canonical metrics
    features: pd.DataFrame                # 1 min: timestamp, service, metrics + log/trace aggregates
    log_templates: pd.DataFrame           # 1 min: timestamp, service, event_id, count
    logs: pd.DataFrame                    # anomalous log lines
    edges: pd.DataFrame                   # 1 min caller->callee stats
    spans: pd.DataFrame                   # span sample
    _cache: dict = field(default_factory=dict, repr=False)

    @property
    def application(self) -> str:
        return self.meta["application"]

    @property
    def source(self) -> str:
        return self.meta["source_dataset"]

    @property
    def start(self) -> float:
        return float(self.metrics["timestamp"].min()) if not self.metrics.empty else float(self.meta.get("start", 0))

    @property
    def end(self) -> float:
        return float(self.metrics["timestamp"].max()) if not self.metrics.empty else float(self.meta.get("end", 0))

    @property
    def services(self) -> list[str]:
        s = set(self.metrics["service"].unique()) if not self.metrics.empty else set()
        return sorted(s | set(self.meta.get("services", [])))

    @property
    def modalities(self) -> dict[str, bool]:
        return {"metrics": not self.metrics.empty,
                "logs": bool(self.meta.get("has_logs")) and not self.log_templates.empty,
                "traces": bool(self.meta.get("has_traces")) and not self.edges.empty}

    def window(self, t0: float, t1: float) -> "CaseData":
        """Telemetry that would already exist at time t1 (live / replay mode).

        Aggregated tables are bucketed: a bucket starting at t covers
        [t, t + width) and is only complete - hence visible - once
        t + width <= t1. Point records (log lines, spans) are visible once
        their own timestamp < t1."""
        def cut(df, width: float):
            if df.empty or "timestamp" not in df:
                return df
            return df[(df["timestamp"] >= t0) & (df["timestamp"] + width <= t1)] if width else \
                df[(df["timestamp"] >= t0) & (df["timestamp"] < t1)]
        step, minute = config.DETECT_STEP_SEC, 60
        return CaseData(self.case_id, self.meta, cut(self.metrics, step), cut(self.features, minute),
                        cut(self.log_templates, minute), cut(self.logs, 0), cut(self.edges, minute),
                        cut(self.spans, 0))


def _read(path, columns=None) -> pd.DataFrame:
    if path.exists():
        return pd.read_parquet(path)
    return pd.DataFrame(columns=columns or [])


def case_exists(case_id: str) -> bool:
    return (config.CASE_STORE / case_id / "meta.json").exists()


@lru_cache(maxsize=32)
def load_case(case_id: str) -> CaseData:
    d = config.CASE_STORE / case_id
    if not (d / "meta.json").exists():
        raise FileNotFoundError(f"case {case_id} not in case store {config.CASE_STORE}")
    meta = json.loads((d / "meta.json").read_text())
    return CaseData(
        case_id=case_id,
        meta=meta,
        metrics=_read(d / "metrics_10s.parquet", ["timestamp", "service"] + CANONICAL_METRICS),
        features=_read(d / "features_1min.parquet", ["timestamp", "service"]),
        log_templates=_read(d / "log_templates_1min.parquet", ["timestamp", "service", "event_id", "count"]),
        logs=_read(d / "logs.parquet", ["timestamp", "service", "message"]),
        edges=_read(d / "edges_1min.parquet", ["timestamp", "source_service", "destination_service"]),
        spans=_read(d / "spans.parquet", ["timestamp", "source_service", "destination_service"]),
    )


def list_cases() -> list[dict]:
    out = []
    for d in sorted(config.CASE_STORE.iterdir()):
        m = d / "meta.json"
        if m.exists():
            out.append(json.loads(m.read_text()))
    return out
