"""P12 authentication, authorization and API hardening tests.

These need no case store: they exercise the auth module and the API against
the throw-away SQLite database configured in conftest.py.
"""
import time

import pytest

from auth_helpers import ENGINEER, PASSWORD, VIEWER, ensure_user, sign_in

PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}


# ------------------------------------------------------------------ passwords
def test_password_hash_roundtrip_and_salt():
    from aiops.auth.passwords import hash_password, verify_password
    h1, h2 = hash_password("s3cret-password"), hash_password("s3cret-password")
    assert h1 != h2 and h1.startswith("scrypt$") and "s3cret" not in h1      # random salt, no plaintext
    assert verify_password("s3cret-password", h1) and verify_password("s3cret-password", h2)
    assert not verify_password("s3cret-passwordX", h1)
    for broken in ("", "plain", "scrypt$1$2", "bcrypt$a$b$c$d$e", "scrypt$x$8$1$AAAA$AAAA"):
        assert verify_password("s3cret-password", broken) is False


def test_password_policy():
    from aiops.auth.passwords import password_problems
    assert password_problems("short")
    assert password_problems(" " * 12)
    assert password_problems("x" * 300)
    assert password_problems("alice@example.com", "Alice@Example.com")
    assert password_problems("a-good-long-password") == []


def test_failure_limiter_window():
    from aiops.auth.ratelimit import FailureLimiter
    lim = FailureLimiter(3, 60)
    for i in range(3):
        assert lim.retry_after("k", now=100 + i) == 0
        lim.fail("k", now=100 + i)
    assert lim.retry_after("k", now=103) > 0          # blocked
    assert lim.retry_after("k", now=161) == 0         # oldest failure left the window
    lim.fail("k", now=170); lim.reset("k")
    assert lim.retry_after("k", now=171) == 0


def test_create_user_rejects_bad_input():
    from aiops.auth import service
    from aiops.db.session import session_scope
    ensure_user(ENGINEER, "engineer")
    with session_scope() as s:
        for kwargs in ({"email": "not-an-email"}, {"role": "admin"}, {"password": "short"}, {"email": ENGINEER.upper()}):
            args = {"email": "new@test.local", "password": PASSWORD, "role": "engineer"} | kwargs
            with pytest.raises(ValueError):
                service.create_user(s, args["email"], args["password"], role=args["role"])


# ------------------------------------------------------------------ every route is protected
def test_every_api_route_requires_sign_in(make_client):
    import re
    from aiops.api.main import app
    c = make_client()
    checked = 0
    for route_path, ops in app.openapi()["paths"].items():     # every documented route, incl. included routers
        for method in (m.upper() for m in ops):
            if (method, route_path) in PUBLIC or route_path == "/api/auth/me":
                continue
            path = re.sub(r"\{[^}]+\}", "X1", route_path)
            resp = c.request(method, path, json={})
            assert resp.status_code == 401, (method, path, resp.status_code)
            checked += 1
    assert checked >= 15
    assert c.get("/api/auth/me").status_code == 401
    assert c.get("/api/health").status_code == 200


# ------------------------------------------------------------------ sign-in
def test_login_sets_hardened_cookie_and_returns_no_secrets(make_client):
    ensure_user(ENGINEER, "engineer")
    c = make_client()
    r = c.post("/api/auth/login", json={"email": "  Engineer@Test.Local ", "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["user"] == {"email": ENGINEER, "display_name": "engineer", "role": "engineer"}
    assert len(body["csrf_token"]) >= 32 and "password" not in r.text
    cookie = r.headers["set-cookie"].lower()
    assert "aiops_session=" in cookie and "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    me = c.get("/api/auth/me").json()
    assert me["user"]["email"] == ENGINEER and me["csrf_token"] == body["csrf_token"]


def test_wrong_password_and_unknown_account_look_the_same(make_client):
    ensure_user(ENGINEER, "engineer")
    c = make_client()
    a = c.post("/api/auth/login", json={"email": ENGINEER, "password": "wrong-password-1"})
    b = c.post("/api/auth/login", json={"email": "nobody@test.local", "password": "wrong-password-1"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "Incorrect e-mail address or password."}
    assert "set-cookie" not in a.headers


@pytest.mark.parametrize("body", [
    {}, {"email": "", "password": ""}, {"email": ENGINEER}, {"password": PASSWORD},
    {"email": "not-an-email", "password": PASSWORD}, {"email": ENGINEER, "password": ""},
    {"email": "a" * 300 + "@test.local", "password": PASSWORD}, {"email": ENGINEER, "password": "p" * 5000},
    {"email": 123, "password": ["x"]},
])
def test_login_input_validation(make_client, body):
    r = make_client().post("/api/auth/login", json=body)
    assert r.status_code == 422
    assert "p" * 300 not in r.text and PASSWORD not in r.text      # submitted values are not echoed


def test_login_malformed_json(make_client):
    r = make_client().post("/api/auth/login", content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 422


@pytest.mark.parametrize("email,password", [
    ("admin'--@test.local", PASSWORD), (ENGINEER, "' OR '1'='1' --"), ('"; DROP TABLE users; --@x.io', "x"),
    ("<script>alert(1)</script>@x.io", PASSWORD),
])
def test_login_injection_attempts_fail_cleanly(make_client, email, password):
    ensure_user(ENGINEER, "engineer")
    r = make_client().post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code in (401, 422)
    sign_in(make_client(), ENGINEER)            # users table intact


def test_repeated_failures_are_rate_limited(make_client):
    from aiops import config
    ensure_user(ENGINEER, "engineer")
    c = make_client()
    for _ in range(config.LOGIN_MAX_FAILURES):
        assert c.post("/api/auth/login", json={"email": ENGINEER, "password": "wrong-password-1"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": ENGINEER, "password": "wrong-password-1"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    # the right password is refused too while locked, otherwise guessing could continue
    assert c.post("/api/auth/login", json={"email": ENGINEER, "password": PASSWORD}).status_code == 429


def test_failed_login_audit_never_stores_the_password(make_client):
    from sqlalchemy import select
    from aiops.db.models import AuditRow
    from aiops.db.session import session_scope
    make_client().post("/api/auth/login", json={"email": "ghost@test.local", "password": "very-secret-guess-77"})
    with session_scope() as s:
        rows = list(s.scalars(select(AuditRow).where(AuditRow.action == "login_failed")))
        assert rows and all("very-secret-guess-77" not in str(r.detail) and "ghost" not in str(r.detail) for r in rows)


# ------------------------------------------------------------------ sessions
def _token(c):
    return c.cookies.get("aiops_session")


def test_forged_and_modified_tokens_are_rejected(make_client):
    c = make_client("engineer")
    good = _token(c)
    for bad in ("forged", good[:-1] + ("A" if good[-1] != "A" else "B"), "x" * 500, ""):
        anon = make_client()
        anon.cookies.set("aiops_session", bad)
        assert anon.get("/api/incidents").status_code == 401
    assert c.get("/api/incidents").status_code == 200


def _age_session(token, **values):
    from aiops.auth.service import token_hash
    from aiops.db.models import AuthSessionRow
    from aiops.db.session import session_scope
    with session_scope() as s:
        row = s.get(AuthSessionRow, token_hash(token))
        for k, v in values.items():
            setattr(row, k, v)


def test_expired_and_idle_sessions_are_rejected(make_client):
    from aiops import config
    c = make_client("engineer")
    _age_session(_token(c), expires_at=time.time() - 1)
    r = c.get("/api/incidents")
    assert r.status_code == 401 and "expired" in r.json()["detail"]
    c2 = make_client("engineer")
    _age_session(_token(c2), last_seen_at=time.time() - config.SESSION_IDLE_MINUTES * 60 - 5)
    assert c2.get("/api/auth/me").status_code == 401


def test_logout_invalidates_the_session_server_side(make_client):
    c = make_client("engineer")
    token = _token(c)
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    replay = make_client()
    replay.cookies.set("aiops_session", token)            # a copied cookie is useless after logout
    assert replay.get("/api/incidents").status_code == 401
    assert make_client().post("/api/auth/logout").status_code == 200   # idempotent when signed out


def test_self_service_password_change(make_client):
    email, old, new = "selfchange@test.local", PASSWORD, "brand-new-password-9"
    ensure_user(email, "viewer")                               # viewers may change their own password too
    me = sign_in(make_client(), email)
    other = sign_in(make_client(), email)                      # a second device
    url = "/api/auth/password"
    # refused: no CSRF header, wrong current password, too short, unchanged
    bare = make_client()
    bare.cookies.set("aiops_session", _token(me))
    assert bare.post(url, json={"current_password": old, "new_password": new}).status_code == 403
    r = me.post(url, json={"current_password": "wrong-password-1", "new_password": new})
    assert r.status_code == 400 and "current password" in r.json()["detail"]
    assert me.post(url, json={"current_password": old, "new_password": "short"}).status_code == 400
    assert me.post(url, json={"current_password": old, "new_password": old}).status_code == 400
    # accepted: this session stays, the other device is signed out, only the new password works
    r = me.post(url, json={"current_password": old, "new_password": new})
    assert r.status_code == 200 and r.json()["changed"] is True
    assert me.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401
    assert make_client().post("/api/auth/login", json={"email": email, "password": old}).status_code == 401
    sign_in(make_client(), email, new)


def test_password_change_guessing_is_rate_limited(make_client):
    from aiops import config
    email = "guess@test.local"
    ensure_user(email, "engineer")
    c = sign_in(make_client(), email)
    body = {"current_password": "wrong-password-1", "new_password": "brand-new-password-9"}
    for _ in range(config.LOGIN_MAX_FAILURES):
        assert c.post("/api/auth/password", json=body).status_code == 400
    r = c.post("/api/auth/password", json=body | {"current_password": PASSWORD})
    assert r.status_code == 429 and "Retry-After" in r.headers     # blocked even with the right password


def test_password_change_and_disable_sign_out_everywhere(make_client):
    from aiops.auth import service
    from aiops.db.session import session_scope
    email = "rotate@test.local"
    ensure_user(email, "engineer")
    c = sign_in(make_client(), email)
    with session_scope() as s:
        service.set_password(s, email, "another-password-456")
    assert c.get("/api/auth/me").status_code == 401
    c = sign_in(make_client(), email, "another-password-456")
    with session_scope() as s:
        service.set_active(s, email, False)
    assert c.get("/api/auth/me").status_code == 401
    r = make_client().post("/api/auth/login", json={"email": email, "password": "another-password-456"})
    assert r.status_code == 401 and r.json()["detail"] == "Incorrect e-mail address or password."


# ------------------------------------------------------------------ authorization + CSRF
# unknown ids: once access is granted the route answers 404 without doing real work
WRITE_ROUTES = [
    ("/api/cases/NO-SUCH-CASE/replay", {}),
    ("/api/recommendations/REC-doesnotexist/decision", {"decision": "approve"}),
    ("/api/live/sessions", {"case_id": "NO-SUCH-CASE"}),
    ("/api/live/sessions/LIVE-doesnotexist/stop", {}),
]


@pytest.mark.parametrize("path,body", WRITE_ROUTES)
def test_writes_need_csrf_header(make_client, path, body):
    c = make_client("engineer")
    good = c.headers.pop("X-CSRF-Token")
    assert c.post(path, json=body).status_code == 403
    assert c.post(path, json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert c.post(path, json=body, headers={"X-CSRF-Token": good}).status_code not in (401, 403)


@pytest.mark.parametrize("path,body", WRITE_ROUTES)
def test_viewer_cannot_change_anything(make_client, path, body):
    c = make_client("viewer")
    r = c.post(path, json=body)
    assert r.status_code == 403 and "viewer" in r.json()["detail"]
    assert c.get("/api/incidents").status_code == 200             # but can read


def test_reviewer_cannot_be_spoofed(make_client):
    """The decision body has no reviewer field any more; a sent one is ignored."""
    from aiops.api.incidents import DecisionIn
    assert "reviewer" not in DecisionIn.model_fields


# ------------------------------------------------------------------ hardening
def test_spa_path_traversal_is_closed(make_client):
    c = make_client()
    for p in ("/..%2f..%2fREADME.md", "/%2e%2e/%2e%2e/README.md", "/..%5c..%5cREADME.md",
              "/..%2f..%2faiops%2fconfig.py", "/..%2f..%2f.venv%2fpyvenv.cfg"):
        r = c.get(p)
        assert "An agentic AIOps system" not in r.text and "DATABASE_URL" not in r.text
        assert "include-system-site-packages" not in r.text
        assert r.status_code in (200, 404)        # 200 = the dashboard's index.html


def test_unknown_api_path_is_json_404(make_client):
    r = make_client("engineer").get("/api/does-not-exist")
    assert r.status_code == 404 and r.json() == {"detail": "Not found."}


def test_security_headers(make_client):
    c = make_client()
    for path in ("/api/health", "/"):
        h = c.get(path).headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert c.get("/api/health").headers["cache-control"] == "no-store"


def test_body_size_limit(make_client):
    r = make_client().post("/api/auth/login", content=b"x" * (70 * 1024), headers={"content-type": "application/json"})
    assert r.status_code == 413


@pytest.mark.parametrize("path", [
    "/api/incidents?limit=-1", "/api/incidents?limit=100000", "/api/incidents?limit=abc",
    "/api/incidents/bad..id", "/api/cases/x%5c..%5cy/ground_truth", "/api/live/sessions/LIVE-x/events?after=-5",
])
def test_invalid_parameters_are_rejected(make_client, path):
    assert make_client("engineer").get(path).status_code in (404, 422)


def test_cors_does_not_allow_other_origins(make_client):
    r = make_client().options("/api/incidents", headers={"Origin": "http://evil.example",
                                                         "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") is None
    r = make_client().get("/api/health", headers={"Origin": "http://evil.example"})
    assert r.headers.get("access-control-allow-credentials") is None
