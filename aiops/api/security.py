"""Request security for the API: who is calling (session cookie), what they may
do (role + CSRF), input patterns, body-size limit, response security headers
and error responses that never leak internals."""
from __future__ import annotations

import hmac
import logging
import re

from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from aiops import config
from aiops.auth.service import CurrentUser, SessionInvalid, resolve_session
from aiops.db.session import session_scope

log = logging.getLogger("aiops.api")

# Case ids (RE2-OB__checkoutservice_cpu__1), incident ids (INC-…), recommendation
# ids (REC-…) and live session ids (LIVE-…): letters, digits, '_' and '-' only,
# so an id can never name a different directory.
ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,127}$"

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "X-CSRF-Token"

_EXPIRED_MSG = "Your session has expired. Please sign in again."


def current_user(request: Request) -> CurrentUser:
    token = request.cookies.get(config.SESSION_COOKIE)
    try:
        with session_scope() as s:
            return resolve_session(s, token)
    except SessionInvalid as e:
        msg = "Not signed in." if e.reason == "missing" else _EXPIRED_MSG
        raise HTTPException(401, msg)


def csrf_protect(request: Request, user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, user.csrf_token):
            raise HTTPException(403, "Missing or invalid CSRF token. Reload the page and try again.")
    return user


def require_engineer(user: CurrentUser = Depends(csrf_protect)) -> CurrentUser:
    """State-changing actions: signed in, valid CSRF header, role engineer."""
    if user.role != "engineer":
        raise HTTPException(403, f"Your role ({user.role}) can view incidents but cannot perform this action.")
    return user


# ------------------------------------------------------------------ middleware (pure ASGI, safe for SSE streams)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")
_DOCS = ("/docs", "/redoc", "/openapi.json")   # FastAPI's docs pages load their UI from a CDN


_UPLOAD_PATH = re.compile(r"^/api/projects/[^/]+/files(/[^/]+/content)?$")
_IMAGE_PATH = re.compile(r"^/api/projects/[^/]+/image$")
_DOC_PATH = re.compile(r"^/api/projects/[^/]+/docs(/[^/]+)?$")


def body_limit(path: str, method: str) -> int:
    """Largest request body accepted for this route (file uploads and documents are bigger)."""
    if method in ("POST", "PUT"):
        if _UPLOAD_PATH.match(path):
            return config.UPLOAD_MAX_BYTES
        if _IMAGE_PATH.match(path):
            return config.IMAGE_MAX_BYTES
    if method in ("POST", "PATCH") and _DOC_PATH.match(path):
        return config.DOC_MAX_BYTES
    return config.MAX_BODY_BYTES


class SecurityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        headers = dict(scope.get("headers") or [])
        length = headers.get(b"content-length")
        limit = body_limit(path, scope.get("method", "GET"))
        if length is not None:
            try:
                too_big = int(length) > limit
            except ValueError:
                too_big = True
            if too_big:
                shown = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit // 1024} kB"
                resp = JSONResponse({"detail": f"Request body too large (limit {shown})."}, 413)
                return await resp(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                h = list(message.get("headers", []))
                names = {k.lower() for k, _ in h}
                extra = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                         (b"referrer-policy", b"no-referrer"),
                         (b"permissions-policy", b"camera=(), microphone=(), geolocation=()")]
                if not path.startswith(_DOCS):
                    extra.append((b"content-security-policy", CSP.encode()))
                if path.startswith("/api/") and b"cache-control" not in names:
                    extra.append((b"cache-control", b"no-store"))
                message["headers"] = h + [(k, v) for k, v in extra if k not in names]
            await send(message)

        await self.app(scope, receive, send_wrapper)


# ------------------------------------------------------------------ error responses
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    """422 without echoing the submitted values (they may contain a password)."""
    errors = [{"loc": [str(x) for x in e.get("loc", ())], "msg": e.get("msg", "invalid value"), "type": e.get("type")}
              for e in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error. The details were written to the server log."}, status_code=500)
