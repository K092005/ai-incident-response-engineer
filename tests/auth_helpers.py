"""Shared test helpers for signed-in API tests. A uniquely named module (not
conftest) so that `tests/` and `dataset_pipeline/tests/` can run in one pytest call."""

# Test-only accounts, created in the throw-away database configured in conftest.py.
PASSWORD = "test-password-123"
ENGINEER = "engineer@test.local"
VIEWER = "viewer@test.local"


def ensure_user(email: str, role: str, password: str = PASSWORD) -> None:
    from aiops.auth import service
    from aiops.db.session import session_scope
    with session_scope() as s:
        if service.get_user(s, email) is None:
            service.create_user(s, email, password, role=role)


def sign_in(client, email: str, password: str = PASSWORD):
    """Signs the TestClient in and makes it send the CSRF header from now on."""
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client
