"""Packages the requested deliverable into
AI_Incident_Response_Combined_Datasets.zip: the three combined CSVs,
labels.csv, dataset_summary.md, and the full reusable pipeline (src/ +
config/ + requirements.txt + a one-command regenerate.py) so the whole
thing can be rebuilt later without depending on anything outside the zip
except the 9 original source archives staying at the paths named in
src/common.py (ARCHIVE_PATHS).

Usage: python package_deliverable.py [deliverable_dir] [output_zip_path]
"""
from __future__ import annotations

import os
import sys
import zipfile

import common

DELIVERABLE_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(common.PIPELINE_ROOT, "deliverable")
OUT_ZIP = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(common.PIPELINE_ROOT), "AI_Incident_Response_Combined_Datasets.zip")

REGENERATE_PY = '''"""One-command regeneration of the 3-CSV deliverable from the 9 source
archives. Run from inside the unzipped package root (the folder containing
this file and src/, config/).

    pip install -r requirements.txt
    python regenerate.py

Edit src/common.py ARCHIVE_PATHS first if the 9 source .zip files are not
at the paths this was originally built against (D:\\Download\\Capstone\\...).
"""
import subprocess
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")

STEPS = [
    ["load_metrics.py"],
    ["prepare_labels.py"],
    ["load_logs.py"],
    ["load_traces.py"],
    ["build_features.py"],
    ["combine_datasets.py"],
    ["build_three_csvs.py", os.path.join(HERE, "output")],
]

for step in STEPS:
    script = step[0]
    args = step[1:]
    print(f"\\n=== running {script} {' '.join(args)} ===")
    subprocess.run([sys.executable, script] + args, cwd=SRC, check=True)

print("\\nDone. Deliverable files are in ./output/")
'''


def main():
    common.ensure_dirs(DELIVERABLE_DIR)
    with open(os.path.join(DELIVERABLE_DIR, "regenerate.py"), "w", encoding="utf-8") as f:
        f.write(REGENERATE_PY)

    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        # the 4 CSVs + summary, at the zip root
        for fname in ["combined_metrics.csv", "combined_logs.csv", "combined_traces.csv", "labels.csv", "dataset_summary.md", "regenerate.py"]:
            path = os.path.join(DELIVERABLE_DIR, fname)
            if os.path.exists(path):
                zf.write(path, fname)
            else:
                print(f"WARNING: {fname} not found in {DELIVERABLE_DIR} - run build_three_csvs.py first")

        zf.write(os.path.join(common.PIPELINE_ROOT, "requirements.txt"), "requirements.txt")
        zf.write(os.path.join(common.PIPELINE_ROOT, "README.md"), "dataset_pipeline_README.md")

        for sub in ("src", "config"):
            src_dir = os.path.join(common.PIPELINE_ROOT, sub)
            for root, _, files in os.walk(src_dir):
                for fn in files:
                    if fn.endswith((".py", ".yaml", ".yml")):
                        full = os.path.join(root, fn)
                        arc = os.path.relpath(full, common.PIPELINE_ROOT)
                        zf.write(full, arc)

    size_mb = os.path.getsize(OUT_ZIP) / 1e6
    print(f"Wrote {OUT_ZIP} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
