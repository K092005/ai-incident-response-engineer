"""P2.4 Log anomaly detector on Drain3 template counts (1-minute buckets).

Per service, against the case's warm-up minutes:
  * novelty  - a template never seen in warm-up AND not in the application's
               known-normal set (templates seen in train cases' normal
               periods), occurring >= MIN_NEW_COUNT times in a minute
  * spike    - a known template whose count is improbably high under a
               Poisson model with the warm-up rate: P(X >= k | lambda) < ALPHA
  * drop     - a high-volume template that (almost) disappears:
               P(X <= k | lambda) < ALPHA  (crashed / stalled service)
Comparing against the baseline is what silences constant background noise
such as Sock Shop's ever-present `UnknownHostException: zipkin`.
A minute bucket [t, t+60) is only complete at t+60, so events are stamped
t+60 (no peeking into an unfinished minute).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.stats import poisson

from aiops import config
from aiops.contracts import AnomalyEvent
from aiops.detection.base import score_from_ratio

ALPHA = 1e-6
MIN_NEW_COUNT = 3
DROP_MIN_LAMBDA = 20
ERRORISH = re.compile(r"error|exception|fail|refused|timeout|timed out|unavailable|panic|fatal|oom|\b5\d\d\b", re.I)


@lru_cache(maxsize=None)
def template_catalog(application: str) -> dict[str, str]:
    p = config.PIPELINE_REPORTS / f"log_templates_{application}.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p, keep_default_na=False)
    return dict(zip(df["event_id"], df["template"]))


@lru_cache(maxsize=None)
def known_normal(application: str) -> frozenset[str]:
    p = config.MODELS_DIR / f"log_known_normal_{application}.json"
    return frozenset(json.loads(p.read_text())) if p.exists() else frozenset()


def _snippets(logs: pd.DataFrame, service: str, event_id: str, t0: float, template: str, k: int = 3) -> list[str]:
    if not logs.empty and "event_id" in logs.columns:
        m = (logs["service"] == service) & (logs["event_id"] == event_id) & \
            (logs["timestamp"] >= t0) & (logs["timestamp"] < t0 + 60)
        msgs = logs.loc[m, "message"].astype(str).str.slice(0, 300).drop_duplicates().head(k).tolist()
        if msgs:
            return msgs
    return [template] if template else []


def detect(log_templates: pd.DataFrame, logs: pd.DataFrame, application: str, start: float,
           after: float | None = None, case_id: str | None = None, alpha: float = ALPHA,
           cooldown_min: int = 2, max_per_service_minute: int = 3) -> list[AnomalyEvent]:
    if log_templates.empty:
        return []
    lt = log_templates[log_templates["timestamp"] >= start // 60 * 60 + 60 * (start % 60 > 0)]  # drop partial first minute
    if lt.empty:
        return []
    warm_end = start + config.WARMUP_SEC
    ref = lt[lt["timestamp"] + 60 <= warm_end]
    n_ref_min = max(ref["timestamp"].nunique(), 1)
    lam = (ref.groupby(["service", "event_id"])["count"].sum() / n_ref_min)
    catalog = template_catalog(application)
    normal = known_normal(application)
    minutes = sorted(lt.loc[lt["timestamp"] + 60 > warm_end, "timestamp"].unique())
    cur = lt.set_index(["timestamp", "service", "event_id"])["count"]

    events: list[AnomalyEvent] = []
    last_fire: dict[tuple, float] = {}
    for t in minutes:
        stamp = float(t + 60)
        if after is not None and stamp < after:
            continue
        cands = []
        here = cur.xs(t, level="timestamp") if t in cur.index.get_level_values(0) else pd.Series(dtype=float)
        for (service, eid), c in here.items():
            tmpl = catalog.get(eid, "")
            errorish = bool(ERRORISH.search(tmpl))
            l = lam.get((service, eid), 0.0)
            if l == 0.0:
                if c >= MIN_NEW_COUNT and eid not in normal:
                    r = 1.0 + 0.5 * errorish + 0.25 * np.log2(c / MIN_NEW_COUNT)
                    cands.append((r, service, eid, "new_template", c, 0.0, tmpl))
            else:
                p = poisson.sf(c - 1, max(l, 0.5))
                if p < alpha and c >= 2 * l + 5:
                    r = np.log10(1 / max(p, 1e-300)) / -np.log10(alpha) * (1 + 0.5 * errorish)
                    cands.append((r, service, eid, "template_spike", c, l, tmpl))
        # disappearing high-volume templates
        for (service, eid), l in lam[lam >= DROP_MIN_LAMBDA].items():
            c = here.get((service, eid), 0)
            p = poisson.cdf(c, l)
            if p < alpha and c <= 0.3 * l:
                r = np.log10(1 / max(p, 1e-300)) / -np.log10(alpha)
                cands.append((r, service, eid, "template_drop", c, l, catalog.get(eid, "")))
        cands.sort(key=lambda x: -x[0])
        per_service: dict[str, int] = {}
        for r, service, eid, kind, c, l, tmpl in cands:
            key = (service, eid, kind)
            if stamp - last_fire.get(key, -1e18) < 60 * (cooldown_min + 1):
                last_fire[key] = stamp
                continue
            last_fire[key] = stamp
            if per_service.get(service, 0) >= max_per_service_minute:
                continue
            per_service[service] = per_service.get(service, 0) + 1
            events.append(AnomalyEvent(
                case_id=case_id, timestamp=stamp, service=service, signal_type="log", detector="logs",
                metric_name=f"{kind}:{eid}", observed_value=float(c), baseline_value=float(l),
                deviation=float(r), score=float(score_from_ratio(r)),
                log_snippets=_snippets(logs, service, eid, float(t), tmpl),
            ))
    return events
