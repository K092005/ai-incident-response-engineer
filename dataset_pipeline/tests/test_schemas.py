import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import common


def test_canonical_schema_columns_present_per_source():
    schema = common.load_schema_mappings()["canonical_schemas"]
    for source in common.SOURCES:
        for table, fname in [("metrics", "metrics.csv"), ("logs", "logs.csv"),
                              ("traces", "traces.csv"), ("dependency_edges", "dependency_edges.csv"),
                              ("labels", "labels.csv")]:
            path = f"{common.PROCESSED_DIR}/{source}/{fname}"
            assert os.path.exists(path), f"missing {path}"
            with open(path, encoding="utf-8") as f:
                header = f.readline().strip().split(",")
            expected = set(schema[table])
            missing = expected - set(header)
            assert not missing, f"{source}/{fname} missing columns {missing}"


def test_combined_files_exist():
    for fname in ["combined_metrics.csv", "combined_logs.csv", "combined_traces.csv",
                  "combined_dependency_edges.csv", "combined_multimodal_features.csv",
                  "combined_labels.csv", "combined_evaluation_labels.csv"]:
        assert os.path.exists(f"{common.COMBINED_DIR}/{fname}"), fname
