"""P10.8 Live-mode evaluation on the TEST split.

Every test case is streamed tick by tick (max speed, nothing persisted, no
agent). Measured per case, with T = injected fault time:
  * detected         an incident opened in [T, T + 10 min]
  * time_to_detect   opened_at - T  (feed time; includes detector persistence
                     and the 20 s tick granularity)
  * false_incident   an incident opened before T
  * RCA AC@1 / AC@3  of the first incident opened after T, using ONLY the data
                     visible `delay` seconds after it opened, for each delay in
                     PROBES -> the accuracy vs. time-to-diagnosis trade-off
  * tick latency     wall-clock processing time per 20 s window: can the
                     pipeline keep up in real time (latency << 20 s)?

Usage: python -m aiops.eval.live_eval [split] [workers]
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

PROBES = (60, 120, 180, 300)
MATCH_WINDOW = 600


def run_case(cid: str) -> dict:
    import os
    os.environ["AIOPS_LLM_DISABLED"] = "1"
    from aiops.data import labels as L
    from aiops.live.session import replay_session
    lab = L.label(cid)
    T, truth = float(lab["fault_start_time"]), lab["root_cause_service"]
    s = replay_session(cid, speed=0, persist=False, run_agent=False, probe_delays=PROBES).run_blocking()
    out = {"case": cid, "source": lab["source_dataset"], "status": s.status, "error": s.error,
           "tick_latency_ms": [round(x * 1000, 1) for x in s.tick_latency],
           "n_incidents": len(s.incidents),
           "false_incident": any(li.opened_at < T for li in s.incidents)}
    after = [li for li in s.incidents if T <= li.opened_at <= T + MATCH_WINDOW]
    if after:
        li = min(after, key=lambda x: x.opened_at)
        out["detected"] = True
        out["time_to_detect"] = li.opened_at - T
        for d in PROBES:
            ranked = li.probes.get(d, [])
            out[f"rank@{d}"] = ranked.index(truth) + 1 if truth in ranked else np.inf
            out[f"effective_delay@{d}"] = min(d, s.feed.info.end - li.opened_at)
    else:
        out["detected"] = False
    return out


def main(split: str = "test", workers: int = 3):
    from aiops import config
    from aiops.data import labels as L
    ids = L.cases_in(split)
    t0 = time.time()
    rows = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(run_case, ids, chunksize=2)):
            rows.append(r)
            if (i + 1) % 25 == 0:
                print(f"  {i+1}/{len(ids)} ({time.time()-t0:.0f}s)", flush=True)
    df = pd.DataFrame(rows)
    lat = np.concatenate([np.array(x) for x in df["tick_latency_ms"] if len(x)])
    det = df[df["detected"]]

    def acc(k, d):
        r = df[f"rank@{d}"].fillna(np.inf) if f"rank@{d}" in df else pd.Series(np.inf, index=df.index)
        r = np.where(df["detected"], r, np.inf)          # missed detections count as misses
        return round(float(np.mean(r <= k)), 4)

    report = {
        "split": split, "cases": int(len(df)), "failed_sessions": int((df["status"] != "finished").sum()),
        "detection": {
            "recall_within_10min": round(float(df["detected"].mean()), 4),
            "false_incident_case_rate": round(float(df["false_incident"].mean()), 4),
            "median_time_to_detect_sec": round(float(det["time_to_detect"].median()), 1) if len(det) else None,
            "p90_time_to_detect_sec": round(float(det["time_to_detect"].quantile(0.9)), 1) if len(det) else None,
        },
        "rca_vs_delay": [
            {"delay_sec": d, "AC@1": acc(1, d), "AC@3": acc(3, d),
             "median_time_to_diagnosis_sec": round(float((det["time_to_detect"] + det[f"effective_delay@{d}"]).median()), 1)
             if len(det) else None}
            for d in PROBES],
        "tick_latency_ms": {"ticks": int(len(lat)), "p50": round(float(np.percentile(lat, 50)), 1),
                            "p95": round(float(np.percentile(lat, 95)), 1), "max": round(float(lat.max()), 1),
                            "note": f"measured with {workers} sessions running in parallel on a laptop CPU"},
        "realtime_headroom_x": round(20000 / float(np.percentile(lat, 95)), 1),
        "seconds": round(time.time() - t0, 1),
    }
    report["by_source"] = {
        s: {"cases": int(len(g)), "recall": round(float(g["detected"].mean()), 4),
            "AC@1@180": round(float(np.mean(np.where(g["detected"], g["rank@180"].fillna(np.inf), np.inf) <= 1)), 4)
            if "rank@180" in g else None}
        for s, g in df.groupby("source")}
    (config.EVAL_DIR / f"live_{split}.json").write_text(json.dumps(report, indent=1))
    df.drop(columns=["tick_latency_ms"]).to_csv(config.EVAL_DIR / f"live_{split}_cases.csv", index=False)
    print(json.dumps({k: v for k, v in report.items() if k != "by_source"}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "test", int(sys.argv[2]) if len(sys.argv) > 2 else 3)
