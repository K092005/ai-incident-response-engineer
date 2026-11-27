"""P4.7 RCA evaluation.

Two modes:
  oracle     anomaly time = injected fault time (the standard RCAEval protocol,
             comparable with published baselines)
  end2end    anomaly time = start of the primary incident found by our own
             detection + correlation (a missed detection counts as a miss)

Metrics per method: AC@1, AC@3, AC@5 (true root cause within top-k),
Avg@5 = mean(AC@1..AC@5), MRR = mean(1/rank). Fault-type accuracy for
RE1/RE2 (classifier on the predicted root, and on the true root).

Usage: python -m aiops.eval.rca_eval [split]
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np
import pandas as pd

from aiops import config
from aiops.correlation.grouping import compression_ratio, correlate, primary_incident
from aiops.data import labels as L
from aiops.data.loader import load_case
from aiops.detection.runner import estimated_onset, run_detection, trigger_detectors
from aiops.rca import fault_classifier
from aiops.rca.engine import build_evidence_frame
from aiops.rca.methods import METHODS, evidence_features
from aiops.topology.graph import app_graph, case_graph

RCA_METHODS = ["nsigma", "baro", "pagerank", "evidence"]


def rank_of(scores: dict[str, float], truth: str) -> float:
    ranked = sorted(scores, key=lambda s: -scores[s])
    return ranked.index(truth) + 1 if truth in ranked else np.inf


def rank_metrics(ranks: pd.Series) -> dict:
    r = ranks.to_numpy(dtype=float)
    ac = {k: float(np.mean(r <= k)) for k in range(1, 6)}
    return {"cases": int(len(r)), "AC@1": round(ac[1], 4), "AC@3": round(ac[3], 4), "AC@5": round(ac[5], 4),
            "Avg@5": round(float(np.mean(list(ac.values()))), 4),
            "MRR": round(float(np.mean(np.where(np.isfinite(r), 1 / r, 0))), 4)}


def scores_for(case, t_a, events):
    ev = build_evidence_frame(case, t_a, events)
    if ev.empty:
        return ev, {m: {} for m in RCA_METHODS}
    g = case_graph(case.application, case.edges, case.services)
    feats = evidence_features(ev, g, case.modalities)
    out = {}
    for m in RCA_METHODS:
        out[m] = METHODS[m](ev, g, case.modalities, feats=feats) if m == "evidence" else METHODS[m](ev, g)
    return ev, out


def main(split: str = "test"):
    t0 = time.time()
    rows, ft_rows, corr_rows = [], [], []
    ids = L.cases_in(split)
    for i, cid in enumerate(ids):
        case = load_case(cid)
        lab = L.label(cid)
        truth, T = lab["root_cause_service"], float(lab["fault_start_time"])
        events = run_detection(case)
        incidents = correlate(events, case.application, app_graph(case.application), cid, trigger=trigger_detectors())
        corr_rows.append({"case": cid, "raw": len(events), "incidents": len(incidents),
                          "ratio": compression_ratio(len(events), incidents)})
        prim = primary_incident(incidents)
        modes = {"oracle": T, "end2end": estimated_onset(prim, case.application) if prim else None}
        for mode, t_a in modes.items():
            if t_a is None:
                for m in RCA_METHODS:
                    rows.append({"case": cid, "source": lab["source_dataset"], "mode": mode, "method": m, "rank": np.inf})
                continue
            ev, sc = scores_for(case, t_a, events)
            for m in RCA_METHODS:
                rows.append({"case": cid, "source": lab["source_dataset"], "mode": mode, "method": m,
                             "rank": rank_of(sc[m], truth), "t_offset": t_a - T})
            fam = L.fault_family(cid)
            if fam and not ev.empty and mode == "oracle":
                pred_root = max(sc["evidence"], key=sc["evidence"].get)
                p_pred, _ = fault_classifier.predict(ev, pred_root)
                p_true, _ = fault_classifier.predict(ev, truth) if truth in ev.index else (None, None)
                ft_rows.append({"case": cid, "truth": fam, "pred_on_predicted_root": p_pred,
                                "pred_on_true_root": p_true})
        if (i + 1) % 25 == 0:
            print(f"  {i+1}/{len(ids)} ({time.time()-t0:.0f}s)", flush=True)

    df = pd.DataFrame(rows)
    report = {"split": split, "cases": len(ids), "methods": {}}
    for (mode, m), g in df.groupby(["mode", "method"]):
        report["methods"].setdefault(mode, {})[m] = {
            "overall": rank_metrics(g["rank"]),
            "by_source": {s: rank_metrics(gg["rank"]) for s, gg in g.groupby("source")},
        }
    e2e = df[(df["mode"] == "end2end") & df["t_offset"].notna()] if "t_offset" in df else pd.DataFrame()
    if not e2e.empty:
        report["end2end_anomaly_time_offset_sec"] = {
            "median": float(e2e.drop_duplicates("case")["t_offset"].median()),
            "p90_abs": float(e2e.drop_duplicates("case")["t_offset"].abs().quantile(0.9))}
    ft = pd.DataFrame(ft_rows)
    if not ft.empty:
        labels_sorted = sorted(ft["truth"].unique())
        report["fault_type"] = {
            "cases": int(len(ft)),
            "accuracy_on_predicted_root": round(float((ft["truth"] == ft["pred_on_predicted_root"]).mean()), 4),
            "accuracy_on_true_root": round(float((ft["truth"] == ft["pred_on_true_root"]).mean()), 4),
            "confusion_on_true_root": pd.crosstab(ft["truth"], ft["pred_on_true_root"]).reindex(
                index=labels_sorted, fill_value=0).to_dict(),
        }
    cr = pd.DataFrame(corr_rows)
    report["correlation"] = {"mean_raw_alerts": round(float(cr["raw"].mean()), 1),
                             "mean_incidents": round(float(cr["incidents"].mean()), 2),
                             "mean_compression_ratio": round(float(cr["ratio"].mean()), 1),
                             "cases_with_single_incident": round(float((cr["incidents"] == 1).mean()), 4)}
    out = config.EVAL_DIR / f"rca_{split}.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    df.to_csv(config.EVAL_DIR / f"rca_{split}_ranks.csv", index=False)
    for mode, d in report["methods"].items():
        for m, r in d.items():
            print(mode, m, r["overall"])
    print("fault type:", {k: v for k, v in report.get("fault_type", {}).items() if k != "confusion_on_true_root"})
    print("correlation:", report["correlation"])
    print(f"done ({time.time()-t0:.0f}s) -> {out}")
    return report


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "test")
