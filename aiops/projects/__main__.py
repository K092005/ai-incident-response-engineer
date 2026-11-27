"""P14 command line: dataset inventory and one project per dataset variant.

    python -m aiops.projects inventory                      # archives, duplicates, variants (read-only)
    python -m aiops.projects setup --owner you@example.com [--member other@example.com:viewer ...]
    python -m aiops.projects analyse --owner you@example.com --per-variant 3

`setup` is idempotent: it creates the original project and one project per
dataset variant only when they do not exist yet, and registers each file only
once (same content = skipped). It never modifies the source archives, the
combined dataset or the original project's incidents; per-variant files are
written as new copies inside artifacts/projects/<project id>/.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select

from aiops import config
from aiops.auth.service import CurrentUser, get_user
from aiops.db.models import ProjectDocRow, ProjectFileRow, ProjectMemberRow, ProjectRow, UserRow
from aiops.db.session import session_scope
from aiops.projects import service as svc
from aiops.projects import storage

csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
COMBINED = config.COMBINED_DIR
DOC_PATH = config.ROOT / "docs" / "ALL_DATASET_PROJECT_INVENTORY.md"
APP_NAME = {"OB": ("online-boutique", "Online Boutique"), "SS": ("sock-shop", "Sock Shop"), "TT": ("train-ticket", "Train Ticket")}
FAMILY_TEXT = {
    "RE1": "RCAEval RE1: metrics only (CPU, memory, disk, delay, loss faults).",
    "RE2": "RCAEval RE2: multi-source telemetry (metrics, logs and, where instrumented, traces) with six fault types.",
    "RE3": "RCAEval RE3: multi-source telemetry with code-level faults whose codes (f1-f5) are not documented.",
}
# per-variant files cut from the combined dataset: (output name, combined file, category, row filter column)
SPLITS = [
    ("combined_metrics.csv", "combined_metrics.csv", "Combined metrics", "source_dataset"),
    ("combined_logs.csv", "combined_logs.csv", "Combined logs", "source_dataset"),
    ("combined_traces.csv", "combined_traces.csv", "Combined distributed traces", "source_dataset"),
    ("labels.csv", "combined_labels.csv", "Ground-truth labels (evaluation only)", "source_dataset"),
    ("multimodal_features.csv", "combined_multimodal_features.csv", "Supporting and processed data", "source_dataset"),
    ("dependency_edges.csv", "combined_dependency_edges.csv", "Supporting and processed data", "source_dataset"),
    ("log_template_counts.csv", "combined_log_template_counts.csv", "Supporting and processed data", "combined_case_id"),
]
MODALITY_OF = {"combined_metrics.csv": "metrics", "combined_logs.csv": "logs", "combined_traces.csv": "traces"}
TIME_COL = {"combined_metrics.csv": "time_window", "combined_logs.csv": "timestamp", "combined_traces.csv": "timestamp"}
CATEGORY_TEXT = {
    "Combined metrics": "1-minute resampled metrics (long format: service, metric_name, value) for this variant only.",
    "Combined logs": "Anomalous/error log lines with their Drain3 template, for this variant only.",
    "Combined distributed traces": "Spans (trace_id, span_id, parent_span_id, services, duration, status) for this variant only.",
    "Ground-truth labels (evaluation only)": "Injected fault per case. Never used as a model input; evaluation only.",
    "Supporting and processed data": "Per-minute multimodal features, observed dependency edges and log-template counts.",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _variant_from(text: str) -> str | None:
    m = re.search(r"(RE\d+)[-_](OB|SS|TT)", text, re.I)
    return f"{m.group(1).upper()}-{m.group(2).upper()}" if m else None


# ------------------------------------------------------------------ inventory
def inventory(check_integrity: bool = True) -> dict:
    sys.path.insert(0, str(config.PIPELINE_DIR / "src"))
    from common import ARCHIVE_PATHS                              # the pipeline's own list of source archives
    found = {Path(p).resolve() for p in ARCHIVE_PATHS.values() if Path(p).exists()}
    for p in config.ROOT.rglob("*.zip"):                          # anything else lying around
        if not any(part in (".venv", "node_modules", "artifacts") for part in p.parts):
            found.add(p.resolve())
    archives, by_hash = [], defaultdict(list)
    for p in sorted(found):
        rel = p.relative_to(config.ROOT).as_posix()
        print(f"[inventory] {rel} …", flush=True)
        item = {"path": rel, "size_bytes": p.stat().st_size, "sha256": _sha256(p)}
        try:
            with zipfile.ZipFile(p) as z:
                infos = z.infolist()
                item["entries"] = len(infos)
                tops = {i.filename.split("/")[0] for i in infos if i.filename.strip("/")}
                item["top_level"] = sorted(tops)[:5]
                item["integrity"] = "ok" if (not check_integrity or z.testzip() is None) else "CRC error"
                if not check_integrity:
                    item["integrity"] = "not checked"
        except (zipfile.BadZipFile, OSError) as e:
            item["integrity"] = f"unreadable: {e}"
        nested_in_extract = "/" in rel and rel.split("/")[0] in {"RE2-OB"} and rel.count("/") > 1
        item["variant"] = _variant_from(Path(rel).name) or (_variant_from(rel) if nested_in_extract else None)
        item["role"] = "part of an extracted copy" if nested_in_extract else ("source archive" if item["variant"] else "unrelated")
        archives.append(item)
        by_hash[item["sha256"]].append(rel)
    for a in archives:
        a["duplicate_of"] = [x for x in by_hash[a["sha256"]] if x != a["path"]]
    extracted = [d.name for d in config.ROOT.iterdir() if d.is_dir() and _variant_from(d.name) == d.name]
    variants = sorted({a["variant"] for a in archives if a["role"] == "source archive" and a["variant"]})
    return {"archives": archives, "variants": variants, "extracted_folders": extracted,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


# ------------------------------------------------------------------ split the combined dataset per variant
def split_combined(variants: list[str], staging: Path) -> dict:
    """One pass over each combined file; rows are routed to <staging>/<variant>/<file> by their own
    source_dataset (or case-id prefix). Returns per-variant row counts, time ranges and services."""
    stats = {v: {} for v in variants}
    for out_name, src_name, _cat, key in SPLITS:
        src = COMBINED / src_name
        if not src.exists():
            print(f"[split] {src_name} missing, skipped")
            continue
        print(f"[split] {src_name} …", flush=True)
        t0 = time.time()
        writers, handles, counts = {}, {}, defaultdict(int)
        tmin, tmax, services = defaultdict(lambda: None), defaultdict(lambda: None), defaultdict(set)
        tcol = TIME_COL.get(src_name)
        with open(src, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)
            ki = header.index(key)
            ti = header.index(tcol) if tcol in header else None
            si = header.index("service") if "service" in header else (header.index("source_service") if "source_service" in header else None)
            for row in reader:
                if len(row) <= ki:
                    continue
                v = row[ki] if key == "source_dataset" else row[ki].split("__")[0]
                if v not in stats:
                    continue
                if v not in writers:
                    (staging / v).mkdir(parents=True, exist_ok=True)
                    handles[v] = open(staging / v / out_name, "w", newline="", encoding="utf-8")
                    writers[v] = csv.writer(handles[v])
                    writers[v].writerow(header)
                writers[v].writerow(row)
                counts[v] += 1
                if ti is not None and row[ti]:
                    try:
                        t = float(row[ti])
                        tmin[v] = t if tmin[v] is None else min(tmin[v], t)
                        tmax[v] = t if tmax[v] is None else max(tmax[v], t)
                    except ValueError:
                        pass
                if si is not None and len(services[v]) < 500:
                    services[v].add(row[si])
        for h in handles.values():
            h.close()
        for v in variants:
            entry = {"rows": counts.get(v, 0), "columns": header}
            if tcol and tmin[v] is not None:
                entry["time_range"] = [datetime.fromtimestamp(tmin[v], timezone.utc).date().isoformat(),
                                       datetime.fromtimestamp(tmax[v], timezone.utc).date().isoformat()]
            if services[v]:
                entry["services"] = len(services[v])
            stats[v][out_name] = entry
        print(f"[split] {src_name}: {dict(counts)} ({time.time() - t0:.0f}s)", flush=True)
    return stats


# ------------------------------------------------------------------ project setup
def _as_user(u: UserRow) -> CurrentUser:
    return CurrentUser(id=u.id, email=u.email, display_name=u.display_name, role=u.role, csrf_token="", session_hash="")


def _register(s, user, p: ProjectRow, path: Path, name: str, kind: str, category_id: str | None, rtype: str | None,
              description: str = "") -> str:
    """Adds a staged file to the project (validated + profiled like an upload); skips identical content."""
    sha = _sha256(path)
    if svc.find_duplicate(s, p, sha) is not None:
        path.unlink(missing_ok=True)
        return "unchanged"
    ext = storage.check_extension(name, kind)
    profile, warnings = storage.validate_and_profile(path, ext, path.stat().st_size)
    fid = svc.new_id("FIL")
    old = s.scalar(select(ProjectFileRow).where(ProjectFileRow.project_id == p.id, ProjectFileRow.display_name == name,
                                                ProjectFileRow.deleted_at.is_(None)))
    if old is not None:          # same name, new content (dataset re-split): keep the old one in the trash
        svc.trash_file(s, user, p, old)
    f, _ = svc.add_file(s, user, p, fid, kind, name, ext, path.stat().st_size, sha, profile, category_id, rtype)
    f.description = description
    if warnings:
        f.labels = ["has-warnings"]
    s.flush()
    storage.commit(path, storage.blob_path(p.id, fid))
    return "added"


def _category(s, user, p, name: str) -> str:
    for c in svc.categories(s, p):
        if c["name"] == name:
            return c["id"]
    return svc.add_category(s, user, p, {"name": name, "description": CATEGORY_TEXT.get(name, "")}).id


def _link(s, user, p, title: str, url: str, rtype: str, description: str) -> None:
    exists = s.scalar(select(ProjectFileRow).where(ProjectFileRow.project_id == p.id, ProjectFileRow.kind == "link",
                                                   ProjectFileRow.url == url, ProjectFileRow.deleted_at.is_(None)))
    if exists is None:
        svc.add_link(s, user, p, {"title": title, "url": url, "resource_type": rtype, "description": description})
    else:
        exists.description = description


def _upsert_doc(s, user, p, title: str, content: str) -> None:
    d = s.scalar(select(ProjectDocRow).where(ProjectDocRow.project_id == p.id, ProjectDocRow.title == title,
                                             ProjectDocRow.deleted_at.is_(None)))
    if d is None:
        svc.add_doc(s, user, p, {"title": title, "content": content})
    elif d.content != content:
        svc.update_doc(s, user, p, d, {"base_version": d.version, "content": content})


def _members(s, user, p, members: list[tuple[str, str]]) -> None:
    for email, role in members:
        u = get_user(s, email)
        if u and not s.scalar(select(ProjectMemberRow).where(ProjectMemberRow.project_id == p.id,
                                                             ProjectMemberRow.user_id == u.id)):
            svc.add_member(s, user, p, email, role if u.role == "engineer" else "viewer")


ORIGINAL = {
    "name": "AI Incident Response Engineer",
    "description": "The original, complete system: anomaly detection, incident correlation, root cause analysis, "
                   "knowledge retrieval and a human-approved investigation agent over all 736 RCAEval cases.",
    "objective": "Detect fault-induced anomalies early, group alerts into incidents, rank the root-cause service with "
                 "verifiable evidence and propose a safe, human-approved next step.",
    "scope": "All nine RCAEval variants together (train/validation/test split 440/146/150). Its incidents, live "
             "sessions and evaluation results live on the Incidents, Live monitoring and Evaluation pages and are "
             "not moved or changed by the dataset-variant projects.",
    "category": "AIOps / Machine learning", "status": "active", "start_date": "2026-10-09",
    "notes": "Start date = first entry of IMPLEMENTATION_PLAN.md. Results: EVALUATION_RESULTS.md.",
    "technologies": ["Python", "FastAPI", "SQLAlchemy", "pandas", "scikit-learn", "PyTorch", "NetworkX",
                     "sentence-transformers", "FAISS", "LangGraph", "React", "TypeScript"],
}


def _variant_doc(v: str, app_title: str, inv_items: list[dict], st: dict, cases: dict, modalities: list[str]) -> str:
    lines = [f"# {v} dataset validation report", "",
             f"Generated {date.today().isoformat()} by `python -m aiops.projects setup` from the real files. "
             "Nothing in this project was invented: every number below was counted from the source.", "",
             "## Provenance", "",
             "| Step | Location |", "|---|---|"]
    for a in inv_items:
        lines.append(f"| Source archive | `{a['path']}` ({a['size_bytes'] / 1048576:.0f} MB, {a['entries']} entries, "
                     f"integrity {a['integrity']}, sha256 `{a['sha256'][:16]}…`) |")
    lines += ["| Pipeline | `dataset_pipeline/src/` (load → harmonise → Drain3 → features → combine), see dataset_pipeline/README.md |",
              f"| Combined dataset | `dataset_pipeline/data/combined/*.csv`, rows with `source_dataset = {v}` |",
              f"| This project | rows of {v} only, copied into this project's storage |", "",
              "## Cases", "",
              f"{cases['total']} cases (train {cases.get('train', 0)}, validation {cases.get('val', 0)}, "
              f"test {cases.get('test', 0)}). Application: {app_title}.", "",
              "## Modalities", "", "| Modality | Status | Rows | Date range (UTC) | Services |", "|---|---|---|---|---|"]
    for f, mod in MODALITY_OF.items():
        e = st.get(f, {"rows": 0})
        status = "available" if mod in modalities else "**missing in the source**"
        rng = " – ".join(e.get("time_range", [])) or "–"
        lines.append(f"| {mod} | {status} | {e['rows']:,} | {rng} | {e.get('services', '–')} |")
    lines += ["", "## Files and schemas", "", "| File | Rows | Columns |", "|---|---|---|"]
    for out_name, *_ in SPLITS:
        e = st.get(out_name)
        if e and e["rows"]:
            lines.append(f"| `{out_name}` | {e['rows']:,} | {', '.join(e['columns'])} |")
    missing = [m for m in ("metrics", "logs", "traces") if m not in modalities]
    lines += ["", "## Checks and limitations", "",
              "- All files share the canonical schema of the combined dataset (`dataset_pipeline/config/schema_mappings.yaml`); "
              "no record of another variant is included (rows filtered by `source_dataset`).",
              "- Timestamps are only comparable within one case (`combined_case_id`); each trial was recorded at its own time.",
              "- `labels.csv` is ground truth for evaluation only; it is never a model input.",
              "- Metrics are 1-minute resampled (count-weighted mean); logs contain anomalous/error lines only; "
              "the full-resolution files stay in `dataset_pipeline/data/processed/" + v + "/`."]
    if missing:
        lines.append(f"- Missing modalities: {', '.join(missing)}. They are absent in the source archive, so nothing was created for them.")
    if v.startswith("RE3"):
        lines.append("- RE3 fault codes (f1–f5) are undocumented, so `fault_type` stays unknown; only the root-cause service is evaluated.")
    if v == "RE3-SS":
        lines.append("- RE3-SS: trace files exist for some trials but contain no usable spans.")
    return "\n".join(lines) + "\n"


def setup(owner_email: str, members: list[tuple[str, str]], check_integrity: bool = True) -> dict:
    inv = inventory(check_integrity)
    staging = config.PROJECTS_DIR / "_staging"
    if staging.exists():
        shutil.rmtree(staging)
    stats = split_combined(inv["variants"], staging)
    meta = defaultdict(lambda: defaultdict(int))
    split_of = {}
    for name in ("train", "val", "test"):
        p = config.SPLITS_DIR / f"{name}_cases.csv"
        if p.exists():
            with open(p, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    split_of[r.get("combined_case_id")] = name
    for d in config.CASE_STORE.iterdir():
        v = d.name.split("__")[0]
        if (d / "meta.json").exists():
            meta[v]["total"] += 1
            meta[v][split_of.get(d.name, "unsplit")] += 1
    result = {"original": None, "projects": {}, "inventory": inv, "stats": stats, "cases": {k: dict(v) for k, v in meta.items()}}

    with session_scope() as s:
        owner = get_user(s, owner_email)
        if owner is None or owner.role != "engineer":
            raise SystemExit(f"{owner_email} must be an existing engineer account (python -m aiops.auth create-user …).")
        user = _as_user(owner)
        orig = s.scalar(select(ProjectRow).where(ProjectRow.kind == "original"))
        if orig is None:
            orig = svc.create_original_project(s, user, ORIGINAL)
            for title, url in (("Project description", "PROJECT.md"), ("Run guide", "MANUAL_RUN_GUIDE.md"),
                               ("Evaluation results", "EVALUATION_RESULTS.md"), ("Algorithms", "ALGORITHMS.md"),
                               ("Implementation log", "IMPLEMENTATION.md"), ("Backend package", "aiops"),
                               ("Dashboard", "dashboard/src"), ("Dataset pipeline", "dataset_pipeline/src")):
                _link(s, user, orig, title, url, "documentation" if url.endswith(".md") else "source_code",
                      "Repository reference (the original project's code and results stay where they are).")
            print(f"[setup] original project created: {orig.id}")
        _members(s, user, orig, members)
        result["original"] = orig.id

    for v in inv["variants"]:
        fam, short = v.split("-")
        app, app_title = APP_NAME[short]
        st = stats.get(v, {})
        modalities = [m for f, m in MODALITY_OF.items() if st.get(f, {}).get("rows", 0) > 0]
        archives = [a for a in inv["archives"] if a["variant"] == v and a["role"] == "source archive"]
        with session_scope() as s:
            user = _as_user(get_user(s, owner_email))
            p = svc.find_variant_project(s, v)
            if p is None:
                p = svc.create_variant_project(s, user, v, app, {
                    "name": f"{v} · {app_title}", "category": "Dataset variant", "status": "active",
                    "start_date": date.today().isoformat(),
                    "description": f"{FAMILY_TEXT[fam]} Application: {app_title}. Independent workspace with only {v} data.",
                    "objective": f"Validate, inspect and analyse the {v} dataset on its own: per-variant files, "
                                 "anomaly detection, incidents, root cause analysis and retrieval limited to this variant.",
                    "scope": f"Only records whose source_dataset is {v}. Other variants and the original project are separate.",
                    "technologies": ["Python", "pandas", "scikit-learn", "PyTorch", "FAISS"],
                })
                print(f"[setup] {v}: project created {p.id}")
            elif p.deleted_at is not None:
                print(f"[setup] {v}: project {p.id} is in the trash, skipped (restore it first)")
                continue
            _members(s, user, p, members)
            pid = p.id
        for out_name, _src, cat, _key in SPLITS:
            staged = staging / v / out_name
            if not staged.exists():
                continue
            with session_scope() as s:
                user = _as_user(get_user(s, owner_email))
                p = s.get(ProjectRow, pid)
                cid = _category(s, user, p, cat)
                state = _register(s, user, p, staged, out_name, "dataset", cid, "dataset",
                                  f"{CATEGORY_TEXT[cat]} Source: dataset_pipeline/data/combined/{_src}, rows with {v}.")
                print(f"[setup] {v}: {out_name} {state}")
        with session_scope() as s:
            user = _as_user(get_user(s, owner_email))
            p = s.get(ProjectRow, pid)
            for a in archives:
                _link(s, user, p, f"Original archive {Path(a['path']).name}", a["path"], "dataset",
                      f"Source archive (kept unchanged at this path, not copied). {a['size_bytes']:,} bytes, "
                      f"{a['entries']} entries, integrity: {a['integrity']}, sha256 {a['sha256']}.")
            for title, url in (("Pipeline: metrics loader", "dataset_pipeline/src/load_metrics.py"),
                               ("Pipeline: combine datasets", "dataset_pipeline/src/combine_datasets.py"),
                               ("Per-variant setup (this script)", "aiops/projects/__main__.py")):
                if (config.ROOT / url).exists():
                    _link(s, user, p, title, url, "source_code", "Processing script reference.")
            cases = result["cases"].get(v, {"total": 0})
            _upsert_doc(s, user, p, f"{v} dataset validation report",
                        _variant_doc(v, app_title, archives, st, cases, modalities))
            p.modalities = modalities
            p.dataset_stats = {"cases": cases, "records": {k: e["rows"] for k, e in st.items()},
                               "source_files": len(archives), "archives": [a["path"] for a in archives],
                               "integrity": sorted({a["integrity"] for a in archives}),
                               "missing_modalities": [m for m in ("metrics", "logs", "traces") if m not in modalities]}
            if p.processing_status in (None, "not_prepared"):
                p.processing_status = "prepared"
            svc.touch(p)
            result["projects"][v] = {"id": pid, "name": p.name, "modalities": modalities}
    shutil.rmtree(staging, ignore_errors=True)
    write_doc(result)
    return result


# ------------------------------------------------------------------ inventory document
def write_doc(result: dict) -> None:
    inv, stats, cases = result["inventory"], result["stats"], result["cases"]
    L = ["# All dataset variants: inventory and projects", "",
         f"Generated {date.today().isoformat()} by `python -m aiops.projects setup` from the actual files "
         f"(archives hashed and CRC-checked {inv['checked_at']}). Regenerate with the same command.", "",
         "## Summary", "",
         f"- Dataset families: {', '.join(sorted({v.split('-')[0] for v in inv['variants']}))}",
         f"- Distinct variants: **{len(inv['variants'])}** ({', '.join(inv['variants'])})",
         f"- Original project: `{result['original']}` (AI Incident Response Engineer, unchanged)",
         f"- Dataset-variant projects: **{len(result['projects'])}** (one per variant)", "",
         "## Source archives", "",
         "| Archive | Variant | Size | Entries | Integrity | Duplicate of | Role |", "|---|---|---|---|---|---|---|"]
    for a in inv["archives"]:
        L.append(f"| `{a['path']}` | {a['variant'] or '–'} | {a['size_bytes'] / 1048576:,.0f} MB | {a.get('entries', '–')} | "
                 f"{a['integrity']} | {', '.join(a['duplicate_of']) or 'none'} | {a['role']} |")
    if inv["extracted_folders"]:
        L.append("")
        L.append(f"Extracted folders found: {', '.join('`' + x + '/`' for x in inv['extracted_folders'])}. They are "
                 "partial extractions of the archive with the same name (not separate variants), so no project was created for them.")
    L += ["", "## Variants, modalities and records", "",
          "| Variant | Project | Cases (train/val/test) | Metrics rows | Log rows | Trace rows | Label rows | Missing |",
          "|---|---|---|---|---|---|---|---|"]
    for v in inv["variants"]:
        pr, st, c = result["projects"].get(v, {}), stats.get(v, {}), cases.get(v, {})
        r = lambda f: f"{st.get(f, {}).get('rows', 0):,}"  # noqa: E731
        missing = [m for f, m in MODALITY_OF.items() if not st.get(f, {}).get("rows")]
        L.append(f"| {v} | `{pr.get('id', '–')}` {pr.get('name', '')} | {c.get('total', 0)} ({c.get('train', 0)}/{c.get('val', 0)}/{c.get('test', 0)}) | "
                 f"{r('combined_metrics.csv')} | {r('combined_logs.csv')} | {r('combined_traces.csv')} | {r('labels.csv')} | {', '.join(missing) or 'none'} |")
    dups = _same_experiment_cases()
    L += ["", "## Possible duplicate trials inside archives", ""]
    if dups:
        L.append("Cases of the same variant with the same root-cause service, fault code and injection time (so probably the "
                 "same experiment exported twice). They are kept, because they are part of the original project's 736 cases "
                 "and its published results; they are listed so that analyses can account for them.")
        L.append("")
        L.append("| Variant | Cases | Injection time (UTC) |")
        L.append("|---|---|---|")
        for (v, t), ids in sorted(dups.items()):
            when = datetime.fromtimestamp(float(t), timezone.utc).isoformat(timespec="seconds") if t else "?"
            L.append(f"| {v} | {', '.join('`' + i + '`' for i in ids)} | {when} |")
    else:
        L.append("None found.")
    L += ["", "## Where the files are", "",
          "- Per-variant files: `artifacts/projects/<project id>/files/<file id>` (names and categories in the project's Datasets tab; "
          "storage is never named after user input). Not in git (`artifacts/projects/` is ignored).",
          "- Source archives: unchanged at the paths above; each project links to its archive with size, entry count, integrity and SHA-256.",
          "- Combined dataset they were cut from: `dataset_pipeline/data/combined/`; full-resolution per-variant files: "
          "`dataset_pipeline/data/processed/<variant>/`.", "",
          "## Limitations", "",
          "- Metrics files are 1-minute resampled; log files contain anomalous/error lines only (see the combination report).",
          "- RE1 has no logs or traces; Sock Shop (RE2-SS, RE3-SS) has no usable traces. No data was created for missing modalities.",
          "- RE3 fault codes are undocumented; RE3 labels give the root-cause service but no fault type.",
          "- Variant projects analyse only their own cases and keep their own incidents, history and past-incident retrieval, "
          "but they use the shared detection/RCA models trained once on the train split of all variants (per-variant retraining is not implemented; "
          "RE3 variants have about 18 training cases each). Runbooks and application notes are shared general knowledge.", ""]
    DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOC_PATH.write_text("\n".join(L), encoding="utf-8")
    print(f"[setup] wrote {DOC_PATH.relative_to(config.ROOT)}")


def _same_experiment_cases() -> dict:
    """Cases sharing variant, root-cause service, fault code and injection time (from the real labels)."""
    groups = defaultdict(list)
    path = COMBINED / "combined_labels.csv"
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                key = (r["source_dataset"], r["root_cause_service"], r["fault_code_raw"], r["fault_start_time"])
                groups[key].append(r["combined_case_id"])
    return {(k[0], k[3]): v for k, v in groups.items() if len(v) > 1}


def analyse(owner_email: str, per_variant: int) -> None:
    from aiops.projects import analysis
    with session_scope() as s:
        user = _as_user(get_user(s, owner_email))
        projects = [(p.id, p.dataset_variant) for p in s.scalars(select(ProjectRow).where(
            ProjectRow.kind == "dataset_variant", ProjectRow.deleted_at.is_(None)).order_by(ProjectRow.dataset_variant))]
        out = {}
        for pid, v in projects:
            p = s.get(ProjectRow, pid)
            cases = [c for c in analysis.project_cases(s, p)["cases"] if c["split"] == "test" and c["incidents"] == 0]
            out[pid] = (v, [c["case_id"] for c in cases[:per_variant]])
    for pid, (v, ids) in out.items():
        for cid in ids:
            r = analysis.replay_case(user, pid, cid)
            print(f"[analyse] {v} {cid}: {len(r['incident_ids'])} incident(s) in {r['seconds']}s")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m aiops.projects", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("inventory", help="list archives, duplicates and variants (read-only)")
    i.add_argument("--no-integrity", action="store_true", help="skip the ZIP CRC check (faster)")
    st = sub.add_parser("setup", help="create the original project and one project per dataset variant")
    st.add_argument("--owner", required=True)
    st.add_argument("--member", action="append", default=[], help="email:role (viewer|editor|owner)")
    st.add_argument("--no-integrity", action="store_true")
    an = sub.add_parser("analyse", help="replay test cases inside each variant project")
    an.add_argument("--owner", required=True)
    an.add_argument("--per-variant", type=int, default=3)
    a = ap.parse_args(argv)
    if a.cmd == "inventory":
        print(json.dumps(inventory(not a.no_integrity), indent=1))
    elif a.cmd == "setup":
        members = [tuple(m.split(":", 1)) if ":" in m else (m, "viewer") for m in a.member]
        r = setup(a.owner, members, not a.no_integrity)
        print(json.dumps({"original": r["original"], "projects": r["projects"]}, indent=1))
    else:
        analyse(a.owner, a.per_variant)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
