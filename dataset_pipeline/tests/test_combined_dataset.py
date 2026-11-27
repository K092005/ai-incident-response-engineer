def test_no_nan_metric_values(combined_metrics):
    assert combined_metrics["value"].isna().sum() == 0


def test_dependency_edge_services_are_known(combined_edges, combined_labels):
    import common
    schema = common.load_schema_mappings()
    app_services = {app: set(cfg["services"]) | set(cfg.get("non_service_pseudo_nodes", []))
                    for app, cfg in schema["applications"].items()}
    if combined_edges.empty:
        return
    merged = combined_edges.merge(combined_labels[["combined_case_id", "application"]], on="combined_case_id", how="left")
    bad = 0
    for app, grp in merged.groupby("application"):
        known = app_services.get(app, set())
        bad += (~grp["source_service"].isin(known)).sum()
        bad += (~grp["destination_service"].isin(known)).sum()
    assert bad == 0


def test_no_row_fanout_in_features(combined_features, combined_metrics):
    feats_per_case = combined_features.groupby("combined_case_id").size()
    metrics_per_case = combined_metrics.groupby("combined_case_id").size()
    over = sum(1 for cid, n in feats_per_case.items() if metrics_per_case.get(cid, 0) and n > metrics_per_case[cid])
    assert over == 0


def test_split_case_isolation():
    import pandas as pd
    import common
    try:
        train = set(pd.read_csv(f"{common.EVAL_DIR}/train_cases.csv")["combined_case_id"])
        val = set(pd.read_csv(f"{common.EVAL_DIR}/val_cases.csv")["combined_case_id"])
        test = set(pd.read_csv(f"{common.EVAL_DIR}/test_cases.csv")["combined_case_id"])
    except FileNotFoundError:
        import pytest
        pytest.skip("splits not generated yet")
    assert not (train & val)
    assert not (train & test)
    assert not (val & test)
