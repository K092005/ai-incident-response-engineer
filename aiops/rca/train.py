"""P4.4 / P4.6 training on the TRAIN split.

* Evidence-weight model: logistic regression over rca.methods.EVIDENCE_FEATURES.
  One row per (case, candidate service); label 1 for the true root cause.
  Pointwise learning-to-rank; class_weight='balanced' because each case has
  one positive among 10-68 candidates. Learned weights are reported.
* Fault-type classifier: HistGradientBoostingClassifier on the TRUE root
  service's shift features (RE1 + RE2 only - RE3 codes are undocumented).

Anomaly time = injected fault time for training rows (labels are allowed on
train). Detector events come from the tuned detectors so the cross-signal
feature matches inference.

Usage: python -m aiops.rca.train
"""
from __future__ import annotations

import json
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from aiops import config
from aiops.data import labels as L
from aiops.data.loader import load_case
from aiops.detection.runner import run_detection
from aiops.rca import fault_classifier
from aiops.rca.engine import build_evidence_frame
from aiops.rca.methods import EVIDENCE_FEATURES, evidence_features, evidence_model_path
from aiops.topology.graph import case_graph


def case_frames(cid: str, t_a: float | None = None):
    case = load_case(cid)
    lab = L.label(cid)
    t_a = float(lab["fault_start_time"]) if t_a is None else t_a
    events = run_detection(case)
    ev = build_evidence_frame(case, t_a, events)
    g = case_graph(case.application, case.edges, case.services)
    feats = evidence_features(ev, g, case.modalities) if not ev.empty else pd.DataFrame()
    return case, lab, events, ev, feats


def main():
    t0 = time.time()
    rows, ft_rows = [], []
    ids = L.cases_in("train")
    for i, cid in enumerate(ids):
        case, lab, events, ev, feats = case_frames(cid)
        if feats.empty:
            continue
        f = feats.copy()
        f["y"] = (f.index == lab["root_cause_service"]).astype(int)
        f["case"] = cid
        rows.append(f)
        fam = L.fault_family(cid)
        if fam and lab["root_cause_service"] in ev.index:
            r = fault_classifier.feature_row(ev, lab["root_cause_service"])
            r["y"] = fam
            ft_rows.append(r)
        if (i + 1) % 50 == 0:
            print(f"  {i+1}/{len(ids)} cases ({time.time()-t0:.0f}s)", flush=True)

    data = pd.concat(rows)
    print(f"evidence rows: {len(data)} ({int(data['y'].sum())} positives)")
    model = Pipeline([("scale", StandardScaler()),
                      ("lr", LogisticRegression(class_weight="balanced", C=1.0, max_iter=2000))])
    model.fit(data[EVIDENCE_FEATURES].to_numpy(), data["y"].to_numpy())
    joblib.dump(model, evidence_model_path())
    lr, sc = model.named_steps["lr"], model.named_steps["scale"]
    weights = {k: round(float(c), 4) for k, c in zip(EVIDENCE_FEATURES, lr.coef_[0])}
    print("standardised evidence weights:", json.dumps(weights, indent=1))

    ft = pd.concat(ft_rows, ignore_index=True)
    clf = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=0)
    clf.fit(ft[fault_classifier.FEATURES], ft["y"])
    joblib.dump(clf, fault_classifier.model_path())
    print(f"fault classifier trained on {len(ft)} cases, classes {list(clf.classes_)}")

    (config.MODELS_DIR / "rca_training_summary.json").write_text(json.dumps({
        "evidence_rows": int(len(data)), "evidence_positives": int(data["y"].sum()),
        "standardised_weights": weights,
        "fault_classifier_cases": int(len(ft)), "fault_classes": [str(c) for c in clf.classes_],
        "seconds": round(time.time() - t0, 1)}, indent=1))


if __name__ == "__main__":
    main()
