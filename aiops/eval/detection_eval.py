"""P2.7 Detection evaluation.

Per case, with T = injected fault time (ground truth) and W = end of warm-up:
  * detected        : >= 1 event in [T, T + HORIZON]
  * delay           : first event time >= T  minus  T
  * false alarm     : >= 1 event in [W, T)  (the system would have opened an
                      incident before anything was wrong)
  * fa_per_hour     : events in [W, T) per hour of normal operation
  * root_flagged    : the true root-cause service has an event in [T, T+HORIZON]
Aggregates: recall, false-alarm case rate, balanced accuracy
(recall + (1 - FA rate)) / 2, median delay - overall and per source.

Usage: python -m aiops.eval.detection_eval [split] [detector ...]
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from aiops import config
from aiops.data import labels as L
from aiops.data.loader import load_case

HORIZON = 300


def case_outcome(events, case, fault_time: float, root: str) -> dict:
    W = case.start + config.WARMUP_SEC
    pre = [e for e in events if W <= e.timestamp < fault_time]
    post = [e for e in events if fault_time <= e.timestamp <= fault_time + HORIZON]
    normal_h = max(fault_time - W, 60) / 3600
    return {
        "detected": bool(post),
        "delay": (min(e.timestamp for e in post) - fault_time) if post else np.nan,
        "false_alarm": bool(pre),
        "fa_per_hour": len(pre) / normal_h,
        "root_flagged": any(e.service == root for e in post),
        "n_events": len(events),
    }


def summarize(rows: pd.DataFrame) -> dict:
    if rows.empty:
        return {}
    recall = rows["detected"].mean()
    fa = rows["false_alarm"].mean()
    return {
        "cases": int(len(rows)),
        "recall": round(float(recall), 4),
        "false_alarm_case_rate": round(float(fa), 4),
        "balanced_accuracy": round(float((recall + 1 - fa) / 2), 4),
        "median_delay_sec": None if rows["delay"].isna().all() else round(float(rows["delay"].median()), 1),
        "false_alarms_per_hour": round(float(rows["fa_per_hour"].mean()), 2),
        "root_service_flagged": round(float(rows["root_flagged"].mean()), 4),
    }


def evaluate(case_ids: list[str], run_fn, label: str = "") -> tuple[dict, pd.DataFrame]:
    """run_fn(case) -> list[AnomalyEvent]"""
    out = []
    for cid in case_ids:
        case = load_case(cid)
        lab = L.label(cid)
        events = run_fn(case)
        r = case_outcome(events, case, float(lab["fault_start_time"]), lab["root_cause_service"])
        r.update(case_id=cid, source=lab["source_dataset"])
        out.append(r)
    rows = pd.DataFrame(out)
    report = {"label": label, "overall": summarize(rows),
              "by_source": {s: summarize(g) for s, g in rows.groupby("source")}}
    return report, rows


if __name__ == "__main__":
    from aiops.detection.runner import available_detectors, run_detection, trigger_detectors

    split = sys.argv[1] if len(sys.argv) > 1 else "test"
    dets = sys.argv[2:] or None
    ids = L.cases_in(split)
    reports = {}
    trig = sorted(trigger_detectors())
    configs = [[d] for d in (dets or ["zscore", "iforest", "lstm_ae", "logs", "traces"])] + [None, trig]
    for cfg in configs:
        if cfg is None:
            name = "union of all detectors"
        elif cfg == trig:
            name = f"incident trigger ({'+'.join(trig)}, chosen on val)"
        else:
            name = "+".join(cfg)
        # modality-specific detectors are scored only where their modality exists
        need = {"logs": "has_logs", "traces": "has_traces"}.get(cfg[0]) if cfg and len(cfg) == 1 else None
        case_ids = [i for i in ids if load_case(i).meta.get(need)] if need else ids
        if need:
            name += f" (cases with {need[4:]} only)"
        rep, _ = evaluate(case_ids, lambda c: run_detection(c, detectors=cfg if cfg else available_detectors(c.application)), name)
        reports[name] = rep
        print(name, json.dumps(rep["overall"]))
    (config.EVAL_DIR / f"detection_{split}.json").write_text(json.dumps(reports, indent=1))
