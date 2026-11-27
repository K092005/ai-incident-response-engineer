"""P6.4 Deterministic explainer (used when no LLM is available or it fails).

Builds the explanation and recommendation purely from the RCA result, the
evidence bundle and the top retrieved runbook, so the system is fully
functional offline and its output is reproducible.
"""
from __future__ import annotations

import re

from aiops.contracts import RCAResult, RetrievedDoc

FAULT_WORDS = {
    "CPU_SATURATION": "CPU saturation", "MEMORY_LEAK": "memory exhaustion", "DISK_IO_STRESS": "disk I/O stress",
    "NETWORK_DELAY": "network delay", "PACKET_LOSS": "packet loss", "SOCKET_EXHAUSTION": "socket exhaustion",
}

# preferred first action per runbook when the template has to choose
PREFERRED = {"RB-CPU": "scale_out", "RB-MEM": "restart_service", "RB-DISK": "reschedule_pod",
             "RB-NETDELAY": "investigate_network", "RB-LOSS": "investigate_network",
             "RB-SOCKET": "tune_connection_pool", "RB-DB": "collect_diagnostics",
             "RB-CRASH": "collect_diagnostics", "RB-VICTIM": "collect_diagnostics",
             "RB-GENERIC": "collect_diagnostics"}


def runbook_steps(doc: RetrievedDoc | None, k: int = 4) -> list[str]:
    if doc is None:
        return []
    m = re.search(r"## Remediation\n(.*?)(\n## |\Z)", doc.text, re.S)
    body = m.group(1) if m else doc.text
    steps = [re.sub(r"^\d+\.\s*", "", line.strip()).replace("**", "")
             for line in body.splitlines() if re.match(r"^\s*\d+\.", line)]
    return steps[:k]


def explain(rca: RCAResult, runbook: RetrievedDoc | None, similar: list[RetrievedDoc]) -> dict:
    top = rca.top
    if top is None:
        return {"explanation": "No anomalous service could be identified from the available telemetry. "
                               "The incident needs manual investigation.",
                "action_id": "manual_investigation", "target": "", "steps": [], "cited_evidence": []}
    svc = top.service
    ev_root = [e for e in rca.evidence if e.service == svc]
    cites = [e.evidence_id for e in ev_root[:3]]
    fault = FAULT_WORDS.get(rca.predicted_fault_type or "", None)
    parts = []
    certainty = {"completed": "most likely", "ambiguous": "possibly (the ranking is ambiguous)",
                 "insufficient_evidence": "tentatively (evidence is weak)"}.get(rca.status, "most likely")
    parts.append(f"Observed: {svc} is {certainty} the root cause "
                 f"(relative score {top.confidence:.0%} among the candidates, not a calibrated probability; method: {rca.method}).")
    for e in ev_root[:3]:
        parts.append(f"- {e.summary} [{e.evidence_id}]")
    if rca.causal_path and len(rca.causal_path) > 1:
        parts.append(f"Propagation: {' -> '.join(rca.causal_path)} (callers wait on {svc}).")
    if fault:
        parts.append(f"Inferred fault type: {fault}"
                     + (f" (classifier score {rca.fault_type_confidence:.0%}, uncalibrated)." if rca.fault_type_confidence else "."))
    if len(rca.candidates) > 1:
        alt = ", ".join(f"{c.service} ({c.confidence:.0%})" for c in rca.candidates[1:3])
        parts.append(f"Other candidates: {alt}.")
    if similar:
        parts.append(f"Similar past incident: {similar[0].title}.")
    if rca.evidence_limitations:
        parts.append("Limitations: " + ", ".join(l.replace("_", " ") for l in rca.evidence_limitations) + ".")
    rb_id = runbook.doc_id if runbook else "RB-GENERIC"
    action = PREFERRED.get(rb_id, "collect_diagnostics")
    if rca.status != "completed":
        action = "collect_diagnostics"
    return {"explanation": "\n".join(parts), "action_id": action, "target": svc,
            "steps": runbook_steps(runbook), "cited_evidence": cites}
