"""P7.3 REST API (FastAPI). Run:  uvicorn aiops.api.main:app --port 8000

Also serves the built dashboard (dashboard/dist) at / when it exists.

Access control (P12): every /api route needs a signed-in user except
GET /api/health and the /api/auth/* routes. Routes that change state need the
engineer role and the X-CSRF-Token header (see aiops/api/security.py).
"""
from __future__ import annotations

import importlib
import json
import logging
import math
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path as PathParam, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from aiops import config
from aiops.agent import llm
from aiops.api.security import (ID_PATTERN, SecurityMiddleware, csrf_protect, current_user, require_engineer,
                                unhandled_error_handler, validation_error_handler)
from aiops.auth import service as auth
from aiops.auth.ratelimit import FailureLimiter
from aiops.auth.service import CurrentUser
from aiops.db.audit import audit
from aiops.db.session import db_kind, session_scope
from aiops.projects.service import ProjectError
from aiops.projects.storage import UploadError
from aiops.api import incidents as incidents_api
from aiops.api import projects as projects_api

log = logging.getLogger("aiops.api")

# ------------------------------------------------------------------- analysis stack (lazy)
# pandas, scikit-learn, PyTorch & co. are imported on first use, not at start-up, so the API
# (sign-in, projects, stored incidents) still starts when a native library cannot be loaded
# (e.g. blocked by Windows Smart App Control). Routes that need them answer 503 with the reason.
_ANALYSIS_ERR: dict = {"error": None, "checked": 0.0}


def analysis(module: str):
    try:
        mod = importlib.import_module(module)
    except ImportError as e:
        _ANALYSIS_ERR.update(error=f"{type(e).__name__}: {e}", checked=time.time())
        raise HTTPException(503, "Analysis features are unavailable on this server because a required library "
                                 f"could not be loaded ({e}). Stored incidents and projects still work.")
    _ANALYSIS_ERR.update(error=None, checked=time.time())
    return mod


def analysis_status() -> dict:
    """Probe (at most once a minute) whether the analysis stack loads."""
    if time.time() - _ANALYSIS_ERR["checked"] > 60:
        try:
            analysis("aiops.service.pipeline")
        except HTTPException:
            pass
    return {"available": _ANALYSIS_ERR["error"] is None, "error": _ANALYSIS_ERR["error"]}

@asynccontextmanager
async def lifespan(_app):
    # live sessions need the detectors + knowledge index in memory; load them once, in the background
    with session_scope() as s:
        auth.purge_expired_sessions(s)
    try:
        analysis("aiops.live.session").warm_in_background()
    except HTTPException as e:
        log.warning("analysis stack not loaded at start-up: %s", e.detail)
    yield


app = FastAPI(title="AI Incident Response Engineer", version="1.0", lifespan=lifespan,
              description="Agentic AIOps: anomaly detection, incident correlation, RCA, RAG and human-approved recommendations.")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-CSRF-Token"])
app.add_middleware(SecurityMiddleware)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)


async def _user_error(_request: Request, exc):
    """ProjectError / UploadError: expected, user-facing problems (status + message)."""
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


async def _db_unavailable(_request: Request, exc: OperationalError):
    log.error("database error: %s", exc)
    return JSONResponse({"detail": "The database is not reachable right now. Please try again shortly."}, status_code=503)


app.add_exception_handler(ProjectError, _user_error)
app.add_exception_handler(UploadError, _user_error)
app.add_exception_handler(OperationalError, _db_unavailable)

# Everything on this router requires a signed-in user; it is mounted below.
api = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
Id = lambda: PathParam(pattern=ID_PATTERN)      # validated path id


def _clean(x):
    """JSON-safe: NaN/inf -> None, numpy -> python."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        f = float(x)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(x, np.integer):
        return int(x)
    return x


# ------------------------------------------------------------------- system
@app.get("/api/health")
def health():
    status = analysis_status()
    try:
        WARM_STATE = analysis("aiops.live.session").WARM_STATE
    except HTTPException:
        WARM_STATE = {"status": "unavailable", "seconds": None, "error": status["error"]}
    try:
        import pyarrow  # noqa: F401  - the case store is parquet; without it nothing can load
        parquet_ok = True
    except ImportError:
        parquet_ok = False
    return {"status": "ok" if parquet_ok and status["available"] else "degraded", "pyarrow": parquet_ok,
            "analysis": status, "database": db_kind(), "llm": {"enabled": llm.available(), "model": config.LLM_MODEL},
            "models": WARM_STATE,
            "cases_in_store": len(list(config.CASE_STORE.glob("*/meta.json")))}


# ------------------------------------------------------------------- authentication (public)
_login_limiter = FailureLimiter(config.LOGIN_MAX_FAILURES, config.LOGIN_WINDOW_MINUTES * 60)
_client_limiter = FailureLimiter(config.LOGIN_MAX_FAILURES * 4, config.LOGIN_WINDOW_MINUTES * 60)
_BAD_LOGIN = "Incorrect e-mail address or password."


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


def _session_payload(u: CurrentUser) -> dict:
    return {"user": u.public(), "csrf_token": u.csrf_token}


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response):
    client = request.client.host if request.client else "unknown"
    email = auth.normalize_email(body.email)
    if not auth.valid_email(email):
        raise HTTPException(422, "Enter a valid e-mail address.")
    key = f"{email}|{client}"
    wait = max(_login_limiter.retry_after(key), _client_limiter.retry_after(client))
    if wait:
        raise HTTPException(429, f"Too many failed sign-in attempts. Try again in {math.ceil(wait / 60)} minute(s).",
                            headers={"Retry-After": str(wait)})
    with session_scope() as s:
        user = auth.authenticate(s, email, body.password)
        if user is None:
            _login_limiter.fail(key)
            _client_limiter.fail(client)
            known = auth.get_user(s, email)
            audit(s, None, "anonymous", "login_failed", user_id=known.id if known else None, client=client)
        else:
            _login_limiter.reset(key)
            token, row = auth.start_session(s, user)
            audit(s, None, user.email, "login", client=client)
            me = CurrentUser(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                             csrf_token=row.csrf_token, session_hash=row.token_hash)
    if user is None:
        raise HTTPException(401, _BAD_LOGIN)
    response.set_cookie(config.SESSION_COOKIE, token, max_age=config.SESSION_HOURS * 3600, httponly=True,
                        samesite="strict", secure=config.COOKIE_SECURE, path="/")
    return _session_payload(me)


@app.get("/api/auth/me")
def me(user: CurrentUser = Depends(current_user)):
    return _session_payload(user)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


@app.post("/api/auth/password")
def change_password(body: PasswordChangeIn, request: Request, user: CurrentUser = Depends(csrf_protect)):
    """Any signed-in user (viewer or engineer) changes their own password. Needs the
    CSRF header and the current password; wrong guesses count towards the sign-in limit.
    Other sessions of the account are signed out; this one stays signed in."""
    client = request.client.host if request.client else "unknown"
    key = f"password-change|{user.email}"
    wait = _login_limiter.retry_after(key)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {math.ceil(wait / 60)} minute(s).",
                            headers={"Retry-After": str(wait)})
    try:
        with session_scope() as s:
            auth.change_own_password(s, user.id, body.current_password, body.new_password, user.session_hash)
            audit(s, None, user.email, "password_changed", client=client)
    except auth.PasswordChangeError as e:
        if "current password" in str(e):
            _login_limiter.fail(key)
            with session_scope() as s:
                audit(s, None, user.email, "password_change_failed", client=client)
        raise HTTPException(400, str(e))
    _login_limiter.reset(key)
    return {"changed": True, "other_sessions_signed_out": True}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    """Ends the server-side session and clears the cookie. Idempotent: an
    already invalid cookie is simply cleared."""
    try:
        user = csrf_protect(request, current_user(request))
    except HTTPException as e:
        if e.status_code != 401:
            raise
        user = None
    if user is not None:
        with session_scope() as s:
            auth.end_session(s, user.session_hash)
            audit(s, None, user.email, "logout")
    response.delete_cookie(config.SESSION_COOKIE, path="/", httponly=True, samesite="strict", secure=config.COOKIE_SECURE)
    return {"signed_out": True}


# ------------------------------------------------------------------- cases
@api.get("/cases")
def cases(split: str | None = Query(None, max_length=16), source: str | None = Query(None, max_length=32),
          application: str | None = Query(None, max_length=64), limit: int = Query(1000, ge=1, le=1000)):
    sp = analysis("aiops.data.labels").split_of()
    out = []
    for m in analysis("aiops.data.loader").list_cases():
        cid = m["combined_case_id"]
        m = {k: m[k] for k in ("combined_case_id", "source_dataset", "application", "has_logs", "has_traces") if k in m}
        m["split"] = sp.get(cid)
        if (split and m["split"] != split) or (source and m["source_dataset"] != source) or \
                (application and m["application"] != application):
            continue
        out.append(m)
    return out[:limit]


@api.post("/cases/{case_id}/replay")
def replay(case_id: str = Id(), method: str = Query("evidence", pattern="^(evidence|pagerank|baro|nsigma)$"),
           user: CurrentUser = Depends(require_engineer)):
    if not analysis("aiops.data.loader").case_exists(case_id):
        raise HTTPException(404, f"unknown case {case_id}")
    ids = analysis("aiops.service.pipeline").process_case(case_id, method=method, actor=user.email)
    return {"case_id": case_id, "incident_ids": ids}


@api.get("/cases/{case_id}/ground_truth")
def ground_truth(case_id: str = Id()):
    """EVALUATION ONLY - never used by the pipeline; shown in the dashboard so
    a demo viewer can check the result against the injected fault."""
    try:
        L = analysis("aiops.data.labels")
        lab = L.label(case_id)
    except KeyError:
        raise HTTPException(404, case_id)
    return _clean({"case_id": case_id, "split": L.split_of().get(case_id), "root_cause_service": lab["root_cause_service"],
                   "fault_type": lab["fault_type"], "fault_start_time": lab["fault_start_time"]})


# ------------------------------------------------------------------- incidents
# Incident routes (list, details, lifecycle, RCA, investigation, status, decisions): aiops/api/incidents.py


# ------------------------------------------------------------------- live mode (P10)
class LiveStartIn(BaseModel):
    case_id: str = Field(pattern=ID_PATTERN)
    speed: float = 10.0
    rca_delay_sec: float = 60.0


@api.post("/live/sessions")
def live_start(body: LiveStartIn, user: CurrentUser = Depends(require_engineer)):
    manager = analysis("aiops.live.manager")
    if not analysis("aiops.data.loader").case_exists(body.case_id):
        raise HTTPException(404, f"unknown case {body.case_id}")
    if not (0.5 <= body.speed <= 120):
        raise HTTPException(422, "speed must be between 0.5x and 120x")
    if not (30 <= body.rca_delay_sec <= 900):
        raise HTTPException(422, "rca_delay_sec must be between 30 and 900")
    try:
        s = manager.start_replay(body.case_id, speed=body.speed, rca_delay_sec=body.rca_delay_sec, started_by=user.email)
    except manager.TooManySessions as e:
        raise HTTPException(429, str(e))
    return _clean(s.state())


@api.get("/live/sessions")
def live_list():
    manager = analysis("aiops.live.manager")
    return _clean([s.state() for s in manager.all_sessions()])


def _live(session_id: str):
    s = analysis("aiops.live.manager").get(session_id)
    if s is None:
        raise HTTPException(404, f"unknown live session {session_id}")
    return s


@api.get("/live/sessions/{session_id}")
def live_state(session_id: str = Id()):
    return _clean(_live(session_id).state())


@api.get("/live/sessions/{session_id}/events")
def live_events(session_id: str = Id(), after: int = Query(-1, ge=-1)):
    """Polling alternative to the SSE stream."""
    return _clean(_live(session_id).events_after(after))


@api.get("/live/sessions/{session_id}/stream")
def live_stream(request: Request, session_id: str = Id()):
    """Server-Sent Events: one `event:` per log entry, `id:` = seq (reconnects
    resume after Last-Event-ID). Ends when the session is finished."""
    s = _live(session_id)
    try:
        last = int(request.headers.get("last-event-id", -1))
    except ValueError:      # malformed header from a client: start from the beginning
        last = -1

    def gen():
        nonlocal last
        yield "retry: 2000\n\n"
        while True:
            evs = s.wait_for_events(last, timeout=10.0)
            for e in evs:
                last = e["seq"]
                yield f"id: {e['seq']}\nevent: {e['type']}\ndata: {json.dumps(_clean(e), default=str)}\n\n"
            if not evs:
                if s.status not in ("created", "warming_up", "running"):
                    yield "event: end\ndata: {}\n\n"
                    return
                yield ": keep-alive\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@api.get("/live/sessions/{session_id}/timeline")
def live_timeline(session_id: str = Id(), metrics: str = Query("cpu,mem,latency_p90,error,throughput", max_length=200),
                  max_services: int = Query(5, ge=1, le=20)):
    """Metric series visible so far. Services: incident candidates/affected
    services first, otherwise the services deviating most from their warm-up."""
    zframe = analysis("aiops.detection.base").zframe
    s = _live(session_id)
    snap = s.feed.snapshot()
    m = snap.metrics
    services: list[str] = []
    for li in s.incidents:
        services += ([li.top] if li.top else []) + [c for c, _ in li.rca_candidates[:2]]
        services += li.incident.affected_services if li.incident else []
    if not m.empty:
        zf = zframe(m, s.feed.info.start)
        recent = zf[zf["timestamp"] >= zf["timestamp"].max() - 60]
        zcols = [c for c in zf.columns if c.startswith("z_")]
        dev = recent.set_index("service")[zcols].abs().max(axis=1).groupby(level=0).max().sort_values(ascending=False)
        services += list(dev.index)
    services = list(dict.fromkeys(x for x in services if x))[:max_services]
    series = []
    for svc in services:
        sm = m[m["service"] == svc]
        for met in metrics.split(","):
            if met in sm.columns and sm[met].notna().any():
                series.append({"service": svc, "metric": met, "points": sm[["timestamp", met]].dropna().values.tolist()})
    return _clean({"now": s.feed.now(), "start": s.feed.info.start, "end": s.feed.info.end,
                   "warmup_end": s.feed.info.start + config.WARMUP_SEC, "services": services, "series": series,
                   "incidents": [{"incident_id": li.incident_id, "opened_at": li.opened_at,
                                  "investigated_at": li.investigated_at} for li in s.incidents]})


@api.post("/live/sessions/{session_id}/stop")
def live_stop(session_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    s = _live(session_id)
    s.stop()
    return {"session_id": session_id, "status": "stopping"}


# ------------------------------------------------------------------- evaluation
@api.get("/eval/summary")
def eval_summary():
    out = {}
    for p in sorted(config.EVAL_DIR.glob("*.json")):
        out[p.stem] = json.loads(p.read_text())
    out["rca_learned_weights"] = analysis("aiops.rca.methods").learned_weights()
    tuning = config.MODELS_DIR / "detection_params.json"
    out["detection_params"] = json.loads(tuning.read_text()) if tuning.exists() else None
    return _clean(out)


api.include_router(incidents_api.router)       # /api/incidents/*, /api/recommendations/* (P15)
api.include_router(projects_api.router)      # /api/projects/* (same sign-in requirement)
app.include_router(api)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def api_not_found(rest: str):
    """Unknown /api paths get a JSON 404 instead of the dashboard's index.html."""
    return JSONResponse({"detail": "Not found."}, status_code=404)


# ------------------------------------------------------------------- dashboard
DIST = Path(config.ROOT / "dashboard" / "dist")
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
    _DIST_ROOT = DIST.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        # resolve() + containment check: an encoded "../" can never leave dashboard/dist
        f = (_DIST_ROOT / path).resolve()
        if path and f.is_relative_to(_DIST_ROOT) and f.is_file():
            return FileResponse(f)
        # index.html must not be cached: it points at the hashed bundles of the latest build
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
