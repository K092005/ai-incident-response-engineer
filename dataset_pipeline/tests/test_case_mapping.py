def test_combined_case_id_is_globally_unique(combined_labels):
    dup = combined_labels["combined_case_id"].duplicated().sum()
    assert dup == 0, f"{dup} duplicate combined_case_id values"


def test_combined_case_id_matches_source_dataset(combined_labels):
    def parse_ok(row):
        parts = row["combined_case_id"].split("__")
        return len(parts) == 3 and parts[0] == row["source_dataset"]
    bad = (~combined_labels.apply(parse_ok, axis=1)).sum()
    assert bad == 0


def test_no_conflicting_labels_per_case(combined_labels):
    conflict = combined_labels.groupby("combined_case_id")[["fault_type", "root_cause_service"]].nunique().gt(1).any(axis=1).sum()
    assert conflict == 0


def test_all_nine_sources_represented(combined_labels):
    import common
    present = set(combined_labels["source_dataset"].unique())
    assert present == set(common.SOURCES), f"missing: {set(common.SOURCES) - present}"
