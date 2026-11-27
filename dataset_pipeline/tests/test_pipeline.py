"""End-to-end sanity checks that the whole pipeline produced a coherent result."""


def test_736_trials_accounted_for(combined_labels):
    # 736 real fault-injection trials across all 9 archives have a usable
    # inject_time.txt + data file (2 further "trial" directory entries exist
    # in RE2-OB's zip index but are empty placeholders with no files at all -
    # see reports/dataset_inventory.csv note). Every one of the 736 real
    # trials must have exactly one label row.
    assert len(combined_labels) == 736, f"expected 736 labeled cases, got {len(combined_labels)}"


def test_every_source_has_at_least_one_fault_type(combined_labels):
    for source, grp in combined_labels.groupby("source_dataset"):
        assert grp["fault_type"].nunique() >= 1


def test_re1_sources_have_no_logs_or_traces(combined_labels):
    re1 = combined_labels[combined_labels["source_dataset"].isin(["RE1-OB", "RE1-SS", "RE1-TT"])]
    assert not re1["has_logs"].any()
    assert not re1["has_traces"].any()


def test_re2_ss_has_no_traces(combined_labels):
    re2ss = combined_labels[combined_labels["source_dataset"] == "RE2-SS"]
    assert not re2ss["has_traces"].any(), "RE2-SS has no traces.csv in the source archive - has_traces must be False"


def test_re3_ss_has_no_usable_traces(combined_labels):
    # RE3-SS ships a traces.csv file in 13/30 trials, but every one is
    # empty of real span data - combine_datasets.py corrects has_traces to
    # reflect that actual parsing outcome, not mere file presence.
    re3ss = combined_labels[combined_labels["source_dataset"] == "RE3-SS"]
    assert not re3ss["has_traces"].any(), "RE3-SS's traces.csv files are all empty - has_traces must be False"


def test_only_re3_ss_has_root_cause_text(combined_labels):
    with_text = combined_labels[combined_labels["has_root_cause_text"]]
    assert set(with_text["source_dataset"].unique()) <= {"RE3-SS"}
