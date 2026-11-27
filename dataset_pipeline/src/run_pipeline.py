"""Runs the full pipeline end to end, in order. Each phase is also runnable
standalone (see each module's __main__). Does NOT call extract_archives.py
(see that module's docstring for why: this pipeline reads directly from the
source .zip files instead of pre-extracting ~40GB to data/raw/).

Usage: python run_pipeline.py [--sources RE1-OB RE2-SS ...]
"""
from __future__ import annotations

import argparse
import time

import build_dependency_graph
import build_features
import build_log_templates
import combine_datasets
import common
import create_splits
import inspect_archives
import load_logs
import load_metrics
import load_traces
import normalize_schemas
import prepare_labels
import validate_outputs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", nargs="*", default=common.SOURCES)
    args = ap.parse_args()

    t0 = time.time()

    print("\n=== Phase 1: inspect archives ===")
    inspect_archives.run()

    print("\n=== Phase 1/3: schema mapping documentation ===")
    normalize_schemas.write_schema_mapping_csv()

    print("\n=== Phase 2: per-source metrics ===")
    for s in args.sources:
        load_metrics.run_source(s)

    print("\n=== Phase 2/3: per-source labels ===")
    for s in args.sources:
        prepare_labels.run_source(s)

    print("\n=== Phase 2: per-source logs ===")
    for s in args.sources:
        load_logs.run_source(s)

    print("\n=== Phase 2/3: per-source traces + dependency edges ===")
    for s in args.sources:
        load_traces.run_source(s)

    print("\n=== Phase 4(D): Drain3 log templates ===")
    build_log_templates.main()

    print("\n=== Phase 4(B): per-source multimodal features ===")
    for s in args.sources:
        build_features.run_source(s)

    print("\n=== Phase 4: combine into one dataset ===")
    combine_datasets.main()

    print("\n=== Phase 4(C): service dependency graph ===")
    build_dependency_graph.main()

    print("\n=== Phase 5: train/val/test case splits ===")
    create_splits.main()

    print("\n=== Phase 6: validation ===")
    validate_outputs.run()

    print(f"\nPipeline finished in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
