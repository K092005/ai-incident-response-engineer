LEAKY_COLUMNS = {"fault_type", "root_cause_service", "fault_start_time", "root_cause_text", "fault_code_raw"}


def test_no_label_leakage_in_multimodal_features(combined_features):
    leaked = LEAKY_COLUMNS & set(combined_features.columns)
    assert not leaked, f"leaked columns in combined_multimodal_features.csv: {leaked}"


def test_no_label_leakage_in_metrics(combined_metrics):
    leaked = LEAKY_COLUMNS & set(combined_metrics.columns)
    assert not leaked, f"leaked columns in combined_metrics.csv: {leaked}"


def test_no_label_leakage_in_dependency_edges(combined_edges):
    leaked = LEAKY_COLUMNS & set(combined_edges.columns)
    assert not leaked, f"leaked columns in combined_dependency_edges.csv: {leaked}"


def test_evaluation_labels_kept_separate_from_features():
    import common
    import pandas as pd
    eval_labels = pd.read_csv(f"{common.COMBINED_DIR}/combined_evaluation_labels.csv", nrows=0)
    feats = pd.read_csv(f"{common.COMBINED_DIR}/combined_multimodal_features.csv", nrows=0)
    # the only columns the two tables should share are join keys
    shared = (set(eval_labels.columns) & set(feats.columns)) - {"combined_case_id", "case_id", "source_dataset"}
    assert not shared, f"ground-truth columns leaking into features via shared names: {shared}"
