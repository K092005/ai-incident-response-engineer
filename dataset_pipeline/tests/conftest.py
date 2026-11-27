import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
import pandas as pd
import common


@pytest.fixture(scope="session")
def combined_labels():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_labels.csv")


@pytest.fixture(scope="session")
def combined_metrics():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_metrics.csv", low_memory=False)


@pytest.fixture(scope="session")
def combined_logs():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_logs.csv", low_memory=False)


@pytest.fixture(scope="session")
def combined_traces():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_traces.csv", low_memory=False)


@pytest.fixture(scope="session")
def combined_edges():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_dependency_edges.csv", low_memory=False)


@pytest.fixture(scope="session")
def combined_features():
    return pd.read_csv(f"{common.COMBINED_DIR}/combined_multimodal_features.csv", low_memory=False)
