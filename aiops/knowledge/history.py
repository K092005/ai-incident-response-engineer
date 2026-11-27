"""P5.3 Historical-incident write-ups, generated from TRAIN-split cases ONLY.

Each write-up reads like a short post-mortem: application, root cause,
fault type, observed symptoms (largest metric shifts of the root cause and of
the services it affected, representative log lines) and the runbook that
applies. Val/test cases are never written up, so retrieval can never hand the
agent the answer to an evaluation case.
"""
from __future__ import annotations

import json

import pandas as pd

from aiops import config
from aiops.data import labels as L
from aiops.data.harmonize import CANONICAL_METRICS
from aiops.data.loader import load_case
from aiops.rca.features import service_shifts
from aiops.topology.graph import app_graph

FAULT_TO_RUNBOOK = {
    "CPU_SATURATION": "RB-CPU", "MEMORY_LEAK": "RB-MEM", "DISK_IO_STRESS": "RB-DISK",
    "NETWORK_DELAY": "RB-NETDELAY", "PACKET_LOSS": "RB-LOSS", "SOCKET_EXHAUSTION": "RB-SOCKET",
}
FAULT_TEXT = {
    "CPU_SATURATION": "CPU saturation", "MEMORY_LEAK": "memory leak / memory exhaustion",
    "DISK_IO_STRESS": "disk I/O stress", "NETWORK_DELAY": "network delay", "PACKET_LOSS": "packet loss",
    "SOCKET_EXHAUSTION": "socket exhaustion",
}
HISTORY_PATH = config.KB_INDEX_DIR / "history_docs.json"


def runbook_for(fault_type: str | None, root: str, application: str) -> str:
    g = app_graph(application)
    if root in g and g.nodes[root].get("datastore"):
        return "RB-DB"
    return FAULT_TO_RUNBOOK.get(fault_type or "", "RB-GENERIC")


def _describe_shifts(ev: pd.DataFrame, svc: str, n: int = 3) -> str:
    cols = [f"shift_{c}" for c in CANONICAL_METRICS]
    s = ev.loc[svc, cols].dropna()
    s = s[s.abs() > 3].sort_values(key=lambda x: -x.abs()).head(n)
    return ", ".join(f"{c.replace('shift_', '')} {'up' if v > 0 else 'down'} {abs(v):.0f}x" for c, v in s.items()) or "no large metric shift"


def write_up(cid: str) -> dict | None:
    case = load_case(cid)
    lab = L.label(cid)
    root, T = lab["root_cause_service"], float(lab["fault_start_time"])
    ev = service_shifts(case, T)
    if ev.empty or root not in ev.index:
        return None
    ft = L.fault_family(cid)
    affected = [s for s in ev.sort_values("max_shift", ascending=False).index if s != root and ev.at[s, "max_shift"] > 3][:4]
    logs = case.logs
    snippets = []
    if not logs.empty:
        lg = logs[(logs["service"] == root) & (logs["timestamp"] >= T)]
        snippets = lg["message"].astype(str).str.slice(0, 160).drop_duplicates().head(2).tolist()
    fault_txt = FAULT_TEXT.get(ft, f"an undocumented fault (code {lab['fault_code_raw']})")
    rb = runbook_for(ft, root, case.application)
    lines = [
        f"Past incident in {case.application}: {fault_txt} in {root}.",
        f"Root cause service: {root}. Symptoms at the root cause: {_describe_shifts(ev, root)}.",
    ]
    if affected:
        lines.append("Also affected: " + "; ".join(f"{s} ({_describe_shifts(ev, s, 2)})" for s in affected) + ".")
    if snippets:
        lines.append("Log lines from the root cause: " + " | ".join(snippets))
    lines.append(f"Resolution guidance: runbook {rb}.")
    return {"doc_id": f"HIST-{cid}", "kind": "incident", "title": f"{fault_txt} in {root} ({case.application})",
            "text": "\n".join(lines),
            "metadata": {"application": case.application, "root_cause_service": root, "fault_type": ft,
                         "runbook": rb, "source_case": cid, "split": "train"}}


def build() -> list[dict]:
    docs = [d for cid in L.cases_in("train") if (d := write_up(cid))]
    assert all(L.split_of()[d["metadata"]["source_case"]] == "train" for d in docs)
    HISTORY_PATH.write_text(json.dumps(docs, indent=1))
    print(f"history: {len(docs)} incident write-ups from train cases -> {HISTORY_PATH}")
    return docs


if __name__ == "__main__":
    build()
