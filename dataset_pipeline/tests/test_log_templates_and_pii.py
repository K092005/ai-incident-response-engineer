"""Drain3 template outputs and PII redaction (added during implementation)."""
import os

import pandas as pd
import pytest

import common

TMPL = f"{common.COMBINED_DIR}/combined_log_template_counts.csv"


@pytest.mark.skipif(not os.path.exists(TMPL), reason="templates not built")
def test_every_log_case_has_template_counts(combined_labels):
    tmpl = pd.read_csv(TMPL, usecols=["combined_case_id", "event_id"])
    with_logs = set(combined_labels.loc[combined_labels["has_logs"], "combined_case_id"])
    missing = with_logs - set(tmpl["combined_case_id"])
    assert not missing, f"{len(missing)} cases with logs but no template counts"


@pytest.mark.skipif(not os.path.exists(TMPL), reason="templates not built")
def test_template_ids_exist_in_catalogs():
    tmpl = pd.read_csv(TMPL, usecols=["event_id"])
    known = set()
    for app in ("online-boutique", "sock-shop", "train-ticket"):
        p = f"{common.REPORTS_DIR}/log_templates_{app}.csv"
        if os.path.exists(p):
            known |= set(pd.read_csv(p, keep_default_na=False)["event_id"])
    assert set(tmpl["event_id"].unique()) <= known


def test_no_card_numbers_left_in_combined_logs(combined_logs):
    if combined_logs.empty:
        return
    msgs = combined_logs["message"].astype(str)
    leaked = msgs.str.contains(r'credit_card_number"?\s*:\s*"?\d{12,19}', regex=True)
    assert leaked.sum() == 0


def test_status_code_heuristic_has_no_latency_false_positive():
    import load_logs
    e, _, _ = load_logs.classify(None, None, pd.Series(["GET /catalogue 200 6.503 ms - -",
                                                          "HttpServerErrorException: 503 Service Unavailable"]))
    assert e.tolist() == [False, True]
