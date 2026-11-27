MIN_TS, MAX_TS = 1546300800, 1798761600  # 2019-01-01 .. 2027-01-01


def test_metrics_timestamps_in_range(combined_metrics):
    bad = (~combined_metrics["time_window"].between(MIN_TS, MAX_TS)).sum()
    assert bad == 0, f"{bad} combined_metrics rows with out-of-range time_window"


def test_logs_timestamps_in_range(combined_logs):
    if combined_logs.empty:
        return
    bad = (~combined_logs["timestamp"].between(MIN_TS, MAX_TS)).sum()
    assert bad == 0, f"{bad} combined_logs rows with out-of-range timestamp"


def test_labels_inject_time_in_range(combined_labels):
    present = combined_labels["fault_start_time"].dropna()
    bad = (~present.between(MIN_TS, MAX_TS)).sum()
    assert bad == 0
    # every one of the 738 known trials must have a fault_start_time - it's
    # present (inject_time.txt) in 100% of source trials per Phase 1 inspection
    assert combined_labels["fault_start_time"].isna().sum() == 0
