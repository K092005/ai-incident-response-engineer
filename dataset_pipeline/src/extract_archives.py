"""Phase 2 utility: on-demand physical extraction of one source archive to
data/raw/<SOURCE>/.

By default this pipeline does NOT pre-extract all 9 archives (they total
~40GB uncompressed vs. ~5.1GB compressed) - every other src/*.py script
reads directly from the .zip files via common.SourceArchive, which never
modifies the originals and avoids that ~40GB of duplicate disk usage. See
reports/data_quality_report.md, section "On data/raw/", for the full
rationale.

This script exists for the case where physical files ARE wanted (e.g. to
hand a trial's raw metrics.csv to a tool that can't read from a zip). It
extracts ONLY the requested source(s), never writes into the original
archive, and is otherwise unused by run_pipeline.py.

Usage: python extract_archives.py RE3-SS [RE3-SS ...]
"""
from __future__ import annotations

import sys
import zipfile

import common


def extract_source(source: str):
    path = common.ARCHIVE_PATHS[source]
    out_dir = f"{common.RAW_DIR}/{source}"
    common.ensure_dirs(out_dir)
    with zipfile.ZipFile(path) as zf:
        zf.extractall(out_dir)
    print(f"Extracted {source} -> {out_dir}")


if __name__ == "__main__":
    sources = sys.argv[1:]
    if not sources:
        print(__doc__)
        sys.exit(1)
    for s in sources:
        extract_source(s)
