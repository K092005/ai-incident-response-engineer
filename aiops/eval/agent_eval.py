"""P5.5 + P6.5 Retrieval and agent evaluation (end-to-end, as the system runs).

Per test case: detection -> correlation -> primary incident -> RCA at the
estimated onset -> retrieval -> agent (up to the approval interrupt).

Retrieval (RE1/RE2: documented fault types):
  runbook_hit@1 / @3     the runbook for the TRUE fault (or the datastore runbook
                         when the true root is a datastore) is ranked 1st / top-3
  similar_same_root@1    the most similar past incident had the same root-cause service
Agent:
  grounded_rate          explanations passing the grounding check
  action_appropriate_rate  recommended action is listed in the true fault's runbook (RE1/RE2)
  safety_blocks          proposals replaced by the safety gate
  median_triage_sec      wall-clock RCA + retrieval + agent, per incident
  llm_used_rate

Usage: python -m aiops.eval.agent_eval [split]
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np
import pandas as pd

from aiops import config
from aiops.agent.graph import retrieve_docs, start_investigation
from aiops.correlation.grouping import correlate, primary_incident
from aiops.data import labels as L
from aiops.data.harmonize import app_services
from aiops.data.loader import load_case
from aiops.detection.runner import estimated_onset, run_detection, trigger_detectors
from aiops.knowledge.history import runbook_for
from aiops.knowledge.index import kb
from aiops.rca.engine import run_rca
from aiops.topology.graph import app_graph


def main(split: str = "test"):
    t_start = time.time()
    rows = []
    ids = L.cases_in(split)
    for i, cid in enumerate(ids):
        case = load_case(cid)
        lab = L.label(cid)
        g = app_graph(case.application)
        datastores = [n for n, d in g.nodes(data=True) if d.get("datastore")]
        events = run_detection(case)
        prim = primary_incident(correlate(events, case.application, g, cid, trigger=trigger_detectors()))
        row = {"case": cid, "source": lab["source_dataset"], "detected": prim is not None}
        if prim is None:
            rows.append(row)
            continue
        t0 = time.time()
        rca = run_rca(case, estimated_onset(prim, case.application), events, prim.incident_id)
        _, inv = start_investigation(prim, rca, case.application, list(app_services(case.application)), datastores)
        row["triage_sec"] = time.time() - t0
        runbooks, similar = retrieve_docs(rca, case.application, set(datastores))
        fam = L.fault_family(cid)
        if fam:
            expected = runbook_for(fam, lab["root_cause_service"], case.application)
            order = [r.doc_id for r in runbooks]
            row["runbook_hit@1"] = bool(order[:1] == [expected])
            row["runbook_hit@3"] = expected in order[:3]
            allowed = (kb().get(expected) or {}).get("metadata", {}).get("action_ids", [])
            row["action_appropriate"] = inv.recommendation.action_id in allowed
        row["similar_same_root@1"] = bool(similar) and similar[0].metadata.get("root_cause_service") == lab["root_cause_service"]
        row["top1_correct"] = bool(rca.top) and rca.top.service == lab["root_cause_service"]
        row["grounded"] = bool(inv.grounding.get("grounded"))
        row["llm_used"] = inv.llm_used
        row["safety_block"] = any("BLOCKED" in s for s in inv.steps_taken)
        rows.append(row)
        if (i + 1) % 25 == 0:
            print(f"  {i+1}/{len(ids)} ({time.time()-t_start:.0f}s)", flush=True)

    df = pd.DataFrame(rows)
    inv_df = df[df["detected"]]

    def rate(col, frame=inv_df):
        s = frame[col].dropna() if col in frame else pd.Series(dtype=float)
        return round(float(s.astype(float).mean()), 4) if len(s) else None

    retrieval = {"split": split, "cases_with_documented_fault": int(inv_df["runbook_hit@1"].notna().sum()) if "runbook_hit@1" in inv_df else 0,
                 "runbook_hit@1": rate("runbook_hit@1"), "runbook_hit@3": rate("runbook_hit@3"),
                 "similar_same_root@1": rate("similar_same_root@1"),
                 "runbook_hit@1_when_rca_correct": rate("runbook_hit@1", inv_df[inv_df["top1_correct"] == True])}  # noqa: E712
    agent = {"split": split, "cases": int(len(df)), "investigated": int(len(inv_df)),
             "grounded_rate": rate("grounded"), "action_appropriate_rate": rate("action_appropriate"),
             "safety_blocks": int(inv_df["safety_block"].sum()) if "safety_block" in inv_df else 0,
             "llm_used_rate": rate("llm_used"),
             "median_triage_sec": round(float(np.median(inv_df["triage_sec"])), 2) if len(inv_df) else None,
             "p95_triage_sec": round(float(np.quantile(inv_df["triage_sec"], 0.95)), 2) if len(inv_df) else None}
    (config.EVAL_DIR / f"retrieval_{split}.json").write_text(json.dumps(retrieval, indent=1))
    (config.EVAL_DIR / f"agent_{split}.json").write_text(json.dumps(agent, indent=1))
    df.to_csv(config.EVAL_DIR / f"agent_{split}_cases.csv", index=False)
    print("retrieval:", retrieval)
    print("agent:", agent)
    print(f"done ({time.time()-t_start:.0f}s)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "test")
