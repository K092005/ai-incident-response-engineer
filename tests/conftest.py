import os
import sys
import tempfile
from pathlib import Path

import pytest

# Isolated database for tests; must be set before aiops.config is imported.
_TMP = tempfile.mkdtemp(prefix="aiops_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP, 'test.db').as_posix()}"
os.environ["AIOPS_LLM_DISABLED"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auth_helpers import ENGINEER, VIEWER, ensure_user, sign_in  # noqa: E402  (after DATABASE_URL is set)
from aiops import config  # noqa: E402

# Project uploads of the tests go to the temp folder, never to artifacts/projects.
config.PROJECTS_DIR = Path(_TMP, "projects")
config.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)


@pytest.fixture(autouse=True)
def _reset_login_limits():
    """Failed sign-ins in one test must not lock out the next one."""
    from aiops.api import main
    main._login_limiter.clear()
    main._client_limiter.clear()
    yield


@pytest.fixture
def make_client():
    """make_client(role) -> TestClient signed in as an engineer/viewer; make_client() -> anonymous."""
    from fastapi.testclient import TestClient
    from aiops.api.main import app

    def make(role: str | None = None, **kw):
        c = TestClient(app, **kw)
        if role:
            email = ENGINEER if role == "engineer" else VIEWER
            ensure_user(email, role)
            sign_in(c, email)
        return c
    return make
