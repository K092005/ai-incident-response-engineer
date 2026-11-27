"""Phase 4(D): log template extraction with Drain3.

Input: data/processed/<SOURCE>/log_masked_counts_1min.csv written by
load_logs.py: per (case, minute, service) counts of each log message after
variable masking (UUIDs, IPs, hex IDs and numbers replaced by tokens, Spring
Boot prefixes stripped).

Drain3 (fixed-depth parse tree, similarity threshold) is fitted once per
APPLICATION over the distinct masked messages of every source of that app,
fed in descending-frequency order so common messages seed the clusters.
Template parsing is unsupervised and uses no labels, so fitting on all cases
does not leak ground truth.

Outputs:
  data/processed/<SOURCE>/log_templates_1min.csv
      combined_case_id, time_window, service, event_id, count
  data/processed/<SOURCE>/logs.csv   (rewritten: event_id / log_template filled
      for every anomalous log row, helper column `masked` dropped)
  reports/log_templates_<application>.csv
      event_id, template, total_count, n_variants
"""
from __future__ import annotations

import sys
import time

import pandas as pd
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

import common
from load_logs import mask_one

SIM_THRESHOLD = 0.4
DEPTH = 4
# Drain3 learns templates from the most frequent distinct messages; the long
# tail (rare variants) is only MATCHED against the learned templates, which
# keeps memory/time bounded. Unmatched tail messages share one "rare" event id.
MAX_LEARN = 150_000


def new_miner() -> TemplateMiner:
    cfg = TemplateMinerConfig()
    cfg.drain_sim_th = SIM_THRESHOLD
    cfg.drain_depth = DEPTH
    cfg.masking_instructions = []      # masking already done in load_logs.mask_messages
    cfg.profiling_enabled = False
    cfg.parametrize_numeric_tokens = True
    return TemplateMiner(config=cfg)


def sources_by_app() -> dict[str, list[str]]:
    schema = common.load_schema_mappings()
    out: dict[str, list[str]] = {}
    for src, cfg in schema["sources"].items():
        if cfg.get("logs_file"):
            out.setdefault(cfg["application"], []).append(src)
    return out


def run_app(app: str, sources: list[str]) -> dict:
    t0 = time.time()
    code = common.load_schema_mappings()["applications"][app]["code"]
    frames = {}
    for src in sources:
        path = f"{common.PROCESSED_DIR}/{src}/log_masked_counts_1min.csv"
        try:
            df = pd.read_csv(path, dtype={"masked": str}, keep_default_na=False, low_memory=False)
        except (FileNotFoundError, pd.errors.EmptyDataError):
            continue
        frames[src] = df
    if not frames:
        return {"application": app, "templates": 0}

    # Re-apply the (idempotent) masking so improved mask rules take effect
    # without re-reading every raw log file.
    remask_cache: dict[str, str] = {}
    for f in frames.values():
        uniq = pd.unique(f["masked"])
        remask_cache.update({m: mask_one(m) for m in uniq if m not in remask_cache})
        f["masked"] = f["masked"].map(remask_cache)
    totals = pd.concat([f[["masked", "count"]] for f in frames.values()]) \
        .groupby("masked")["count"].sum().sort_values(ascending=False)

    miner = new_miner()
    cluster_of: dict[str, int | None] = {}
    for msg in totals.index[:MAX_LEARN]:
        cluster_of[msg] = miner.add_log_message(msg if msg else "<EMPTY>")["cluster_id"]
    for msg in totals.index[MAX_LEARN:]:
        c = miner.match(msg if msg else "<EMPTY>")
        cluster_of[msg] = c.cluster_id if c is not None else None
    templates = {c.cluster_id: c.get_template() for c in miner.drain.clusters}

    rare = f"{code}-E-RARE"
    event_of = {m: (f"{code}-E{cid}" if cid is not None else rare) for m, cid in cluster_of.items()}
    template_of_event = {f"{code}-E{cid}": t for cid, t in templates.items()}
    template_of_event[rare] = "<rare unmatched message>"

    catalog = pd.DataFrame({"masked": totals.index, "count": totals.values})
    catalog["event_id"] = catalog["masked"].map(event_of)
    catalog = catalog.groupby("event_id").agg(total_count=("count", "sum"), n_variants=("masked", "size")).reset_index()
    catalog["template"] = catalog["event_id"].map(template_of_event)
    catalog = catalog.sort_values("total_count", ascending=False)[["event_id", "template", "total_count", "n_variants"]]
    catalog.to_csv(f"{common.REPORTS_DIR}/log_templates_{app}.csv", index=False)

    for src, df in frames.items():
        df["event_id"] = df["masked"].map(event_of)
        out = df.groupby(["combined_case_id", "time_window", "service", "event_id"], as_index=False)["count"].sum()
        out.to_csv(f"{common.PROCESSED_DIR}/{src}/log_templates_1min.csv", index=False)

        logs_path = f"{common.PROCESSED_DIR}/{src}/logs.csv"
        logs = pd.read_csv(logs_path, dtype={"masked": str}, keep_default_na=False, low_memory=False)
        if not logs.empty:
            # masking is deterministic, so the message itself identifies its template
            masked = logs["masked"] if "masked" in logs.columns else logs["message"].astype(str)
            masked = masked.map(lambda m: remask_cache.get(m) or mask_one(m))
            def eid(m: str) -> str:
                if m in event_of:
                    return event_of[m]
                c = miner.match(m or "<EMPTY>")
                return f"{code}-E{c.cluster_id}" if c is not None else rare
            logs["event_id"] = masked.map(eid)
            logs["log_template"] = logs["event_id"].map(template_of_event)
            logs = logs.drop(columns=[c for c in ["masked"] if c in logs.columns])
            logs.to_csv(logs_path, index=False)

    elapsed = time.time() - t0
    print(f"[{app}] {len(remask_cache)} stored masked strings -> {len(totals)} after re-masking -> "
          f"{len(catalog)} templates ({elapsed:.1f}s)", flush=True)
    return {"application": app, "sources": sources, "distinct_masked_messages": int(len(totals)),
            "templates": int(len(catalog)), "elapsed_sec": round(elapsed, 1)}


def main(apps: list[str] | None = None):
    by_app = sources_by_app()
    summaries = [run_app(app, srcs) for app, srcs in by_app.items() if not apps or app in apps]
    common.write_json(f"{common.REPORTS_DIR}/build_log_templates_summary.json", summaries)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
