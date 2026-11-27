"""One command to (re)build everything after the raw archives are in place.

    python -m aiops.build_all                 # every stage below, in order
    python -m aiops.build_all rca eval        # only some stages

Stages
  data       dataset_pipeline: logs -> traces -> Drain3 templates -> features -> combine -> graphs -> validate
  store      per-case store (10 s metrics, tables, meta.json)
  detect     train + tune detectors (z-score, Isolation Forest, LSTM-AE, logs, traces) on train/val
  rca        train evidence weights + fault classifier (train split)
  kb         past-incident write-ups (train split) + FAISS index
  eval       detection / RCA / retrieval / agent evaluation on the TEST split
  report     EVALUATION_RESULTS.md from the eval JSON files
"""
from __future__ import annotations

import subprocess
import sys
import time

from aiops import config

PIPE_SRC = config.PIPELINE_DIR / "src"


def _py(*args, cwd=None):
    print(f"\n$ python {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, *args], cwd=cwd or config.ROOT, check=True)


def stage_data():
    for script in ["load_logs.py", "load_traces.py", "build_log_templates.py", "build_features.py",
                   "combine_datasets.py", "build_dependency_graph.py", "validate_outputs.py"]:
        _py(script, cwd=PIPE_SRC)
    # NOTE: create_splits.py is intentionally NOT re-run: the train/val/test
    # assignment must never change once models have been tuned on it.


def stage_store():
    _py("-m", "aiops.data.build_case_store", "all")


def stage_detect():
    _py("-m", "aiops.detection.train")


def stage_rca():
    _py("-m", "aiops.rca.train")


def stage_kb():
    _py("-m", "aiops.knowledge.history")
    _py("-m", "aiops.knowledge.index")


def stage_eval():
    _py("-m", "aiops.eval.detection_eval", "test")
    _py("-m", "aiops.eval.rca_eval", "test")
    _py("-m", "aiops.eval.agent_eval", "test")


def stage_report():
    _py("-m", "aiops.eval.report")


STAGES = {"data": stage_data, "store": stage_store, "detect": stage_detect, "rca": stage_rca,
          "kb": stage_kb, "eval": stage_eval, "report": stage_report}

if __name__ == "__main__":
    chosen = sys.argv[1:] or list(STAGES)
    for name in chosen:
        t0 = time.time()
        print(f"\n===== stage: {name} =====", flush=True)
        STAGES[name]()
        print(f"===== {name} done in {time.time()-t0:.0f}s =====", flush=True)
