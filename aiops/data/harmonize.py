"""Unify metric names across RCAEval generations and drop pseudo-nodes.

RE1 uses `latency`/`load`; RE2/RE3 use `latency-50`/`latency-90`/`workload`/
`diskio`/`socket`. Every downstream module only ever sees CANONICAL names.
"""
from __future__ import annotations

from functools import lru_cache

import pandas as pd
import yaml

from aiops import config

CANONICAL_METRICS = ["cpu", "mem", "latency_p50", "latency_p90", "throughput", "error", "disk_io", "sockets"]

# canonical -> raw names in priority order (first non-null wins)
METRIC_SOURCES = {
    "cpu": ["cpu"],
    "mem": ["mem"],
    "latency_p50": ["latency-50", "latency"],
    "latency_p90": ["latency-90", "latency"],
    "throughput": ["workload", "load"],
    "error": ["error"],
    "disk_io": ["diskio"],
    "sockets": ["socket"],
}

LOG_TRACE_COLUMNS = ["log_count", "error_count", "exception_count", "timeout_count",
                     "trace_request_count", "trace_error_count", "mean_trace_latency_ms", "max_trace_latency_ms"]


@lru_cache(maxsize=1)
def schema() -> dict:
    with open(config.PIPELINE_CONFIG / "schema_mappings.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=None)
def pseudo_nodes(application: str) -> frozenset[str]:
    return frozenset(schema()["applications"][application].get("non_service_pseudo_nodes", []) or [])


@lru_cache(maxsize=None)
def app_services(application: str) -> tuple[str, ...]:
    return tuple(schema()["applications"][application]["services"])


@lru_cache(maxsize=None)
def service_aliases(application: str) -> dict[str, str]:
    return dict(schema()["applications"][application].get("trace_service_name_aliases", {}) or {})


def application_of(source: str) -> str:
    return schema()["sources"][source]["application"]


def harmonize_wide(df: pd.DataFrame) -> pd.DataFrame:
    """Wide frame with raw metric columns -> same frame with canonical metric
    columns (raw metric columns removed). Missing metrics become NaN."""
    out = df.copy()
    for canon, raws in METRIC_SOURCES.items():
        val = pd.Series(float("nan"), index=out.index)
        for raw in raws:
            if raw in out.columns:
                val = val.fillna(pd.to_numeric(out[raw], errors="coerce"))
        out[canon] = val
    raw_cols = {r for raws in METRIC_SOURCES.values() for r in raws} - set(CANONICAL_METRICS)
    return out.drop(columns=[c for c in raw_cols if c in out.columns])


def canonical_metric_name(raw: str) -> str | None:
    for canon, raws in METRIC_SOURCES.items():
        if raw in raws:
            return canon
    return None


def drop_pseudo(df: pd.DataFrame, application: str, cols=("service",)) -> pd.DataFrame:
    bad = pseudo_nodes(application)
    mask = pd.Series(True, index=df.index)
    for c in cols:
        if c in df.columns:
            mask &= ~df[c].isin(bad)
    return df[mask]
