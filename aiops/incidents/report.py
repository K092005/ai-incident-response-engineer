"""P15 project report (Markdown) and incident export (CSV), built only from the
project's own stored records (same Scope as every other incident query)."""
from __future__ import annotations

import csv
import io
import time

from aiops.incidents import lifecycle as LC
from aiops.incidents import views as V


def _t(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts)) if ts else "–"


def markdown(s, scope: V.Scope, project) -> str:
    items, total = V.list_incidents(s, scope, {"limit": 10 ** 9, "offset": 0, "sort": "detected", "order": "asc"})
    st = V.stats(s, scope, {})
    rca = V.project_rca(s, scope)
    anom = V.project_anomalies(s, scope, limit=0)
    name = project.name if project else "AI Incident Response Engineer (original project)"
    L = [f"# Incident report: {name}", "",
         f"Generated {_t(time.time())} from the records stored for this project only. No values are estimated or invented.", ""]
    if project is not None and getattr(project, "kind", None) == "dataset_variant":
        stt = project.dataset_stats or {}
        L += [f"- Dataset variant: **{project.dataset_variant}** ({project.application})",
              f"- Telemetry available: {', '.join(project.modalities or []) or 'unknown'}"
              + (f"; missing: {', '.join(stt.get('missing_modalities', []))}" if stt.get("missing_modalities") else ""),
              f"- Cases in the variant: {stt.get('cases', {}).get('total', '–')}", ""]
    L += ["## Summary", "",
          "| Measure | Value |", "|---|---|",
          f"| Incidents | {total} |", f"| Open (not resolved, closed or false positive) | {st['open']} |",
          f"| Critical / warning / info | {st['critical']} / {st['warning']} / {st['info']} |",
          f"| Awaiting approval | {st['awaiting_approval']} |", f"| Resolved or closed | {st['resolved']} |",
          f"| Anomaly events in these incidents | {anom['total']} |",
          f"| Incidents with RCA | {rca['total']} (identified {rca['by_status'].get('completed', 0)}, "
          f"ambiguous {rca['by_status'].get('ambiguous', 0)}, inconclusive {rca['by_status'].get('insufficient_evidence', 0)}) |", "",
          "Severity follows the documented rules in `aiops/detection/severity.py` (critical / warning / info; there is no separate 'high' level).", "",
          "## Status", "", "| Status | Incidents |", "|---|---|"]
    L += [f"| {LC.LABEL[k]} | {v} |" for k, v in st["by_status"].items() if v]
    if rca["root_cause_services"]:
        L += ["", "## Probable root-cause services (conclusive RCA only)", "", "| Service | Incidents |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in sorted(rca["root_cause_services"].items(), key=lambda x: -x[1])]
    if anom["by_detector"]:
        L += ["", "## Anomalies by detector and modality", "",
              "| Detector | Events |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(anom["by_detector"].items())]
        L += ["", "| Modality | Events |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(anom["by_modality"].items())]
    L += ["", "## Incidents", "", "| Incident | Title | Severity | Status | Detected (telemetry time) | Root cause | Case |", "|---|---|---|---|---|---|---|"]
    for i in items:
        L.append(f"| {i['id']} | {i['title']} | {i['severity']} | {i['status_label']} | {_t(i['start_time'])} | "
                 f"{i['root_cause_status']}{(': ' + i['top_candidate']['service']) if i['top_candidate'] and i['root_cause_status'] == 'identified' else ''} | {i['case_id']} |")
    if not items:
        L.append("| – | No incidents have been detected in this project yet. | | | | | |")
    L += ["", "## Limitations", "",
          "- Telemetry is replayed from recorded RCAEval experiments; detection timestamps are recording times.",
          "- RCA scores are relative (softmax), not calibrated probabilities. Approved actions are recorded as dry runs; nothing is executed.", ""]
    return "\n".join(L)


CSV_FIELDS = ["id", "title", "project_name", "dataset_variant", "case_id", "application", "severity", "status",
              "start_time_utc", "affected_services", "root_cause_status", "top_candidate", "recommendation", "owner", "updated_at_utc"]


def csv_text(s, scope: V.Scope) -> str:
    items, _ = V.list_incidents(s, scope, {"limit": 10 ** 9, "offset": 0, "sort": "detected", "order": "asc"})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_FIELDS)
    for i in items:
        w.writerow([i["id"], i["title"], i["project_name"], i["dataset_variant"] or "", i["case_id"], i["application"],
                    i["severity"], i["status"], _t(i["start_time"]), ";".join(i["affected_services"]), i["root_cause_status"],
                    (i["top_candidate"] or {}).get("service", ""), (i["recommendation"] or {}).get("action_id", ""),
                    i["owner"] or "", _t(i["updated_at"])])
    return buf.getvalue()
