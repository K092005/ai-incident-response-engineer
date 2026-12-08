# IMPLEMENTATION.md: live task tracker and change log

Phases P0–P11 (data pipeline → detection → RCA → agent → API → dashboard → live mode) are recorded in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), now frozen. This file tracks everything from **P12 (hardening: authentication, security, UI/UX, tests, documentation)** on. Times are IST (UTC+05:30), taken from the machine clock.

## A. Current status

| Item | State (2026-11-02 16:45 IST) |
|---|---|
| Current phase | **P15 project-wise incident management**: VERIFIED locally (tests + browser), committed on `feature/project-incident-management`, **not pushed** until the owner approves |
| Current task | **P16 account self-service** (2026-12-01): change password (any signed-in user), "Forgot password?" page (administrator reset, no e-mail), simple demo passwords. Status: VERIFIED (tests + browser), awaiting the owner's approval to commit. P15 pushed to GitHub 2026-12-01 (`feature/project-incident-management`, backup branch `backup/before-password-changes`) |
| Completed | H0 audit, H1 traversal fix, H2 auth backend, H3 authorization, H4 validation/headers/errors, H5 sign-in UI, H6 UI/UX pass, H7 tests, H8 docs, H9 final verification |
| In progress / blocked / failed | none |
| Build | dashboard `tsc` + ESLint clean, `vite build` OK |
| Tests | 2026-11-27 (P15): `pytest tests` **190 passed**, `pytest dataset_pipeline/tests` **27 passed**; ESLint, `tsc`, `vite build` clean |
| Critical issues open | none known. Remaining risks: section D "Open risks" |

---

## B. Plan: P12 tasks

| ID | Objective | Files expected to change | Depends on | Approach | Risks | Acceptance criteria | Test strategy | Status | Actual result |
|---|---|---|---|---|---|---|---|---|---|
| H0 | Audit the project, record findings and baseline | IMPLEMENTATION.md, CLAUDE.md | – | Read code, run tests/lint/tsc, probe API with TestClient | none | Audit table + baseline recorded | run suites | VERIFIED | 21/21 pytest, lint + tsc clean; 15 findings (section D) |
| H1 | Close the path-traversal file read in the SPA fallback | aiops/api/main.py | H0 | Resolve the path, serve only files inside `dashboard/dist` | breaking static files | `/..%2f..%2fREADME.md` → index.html or 404, never the file | regression test | VERIFIED | `spa()` resolves the path and requires it inside `dashboard/dist`; 5 encoded-traversal variants tested (`test_spa_path_traversal_is_closed`) |
| H2 | Authentication backend: users, password hashing, sessions, login/logout/me, rate limit, CLI | aiops/auth/* (new), aiops/db/models.py, aiops/config.py, aiops/api/security.py (new), aiops/api/main.py | H0 | stdlib `hashlib.scrypt`; random 256-bit session token in HttpOnly SameSite=Strict cookie, SHA-256 stored in DB; absolute + idle expiry; CSRF header token; in-memory failure limiter; admin CLI | lockout of the demo; SQLite table creation on an existing DB | login/logout/me work; wrong password and unknown account give the same 401; 429 after repeated failures; expired/forged/revoked tokens → 401 | pytest unit + API tests | VERIFIED | `aiops/auth/` (passwords, service, ratelimit, CLI), `users` + `auth_sessions` tables, `/api/auth/login|me|logout`; 20+ tests |
| H3 | Authorization on every API route | aiops/api/main.py, aiops/service/pipeline.py | H2 | one protected `APIRouter`; engineer role + CSRF on state changes; actor/reviewer from session | breaking SSE (EventSource cannot send headers; cookie only) and existing tests | every `/api` route except health/login/me → 401 anonymous; viewer → 403 on POSTs; reviewer cannot be spoofed | route-enumeration test, role tests, update existing API tests | VERIFIED | protected `APIRouter`; `require_engineer` (+CSRF) on 4 write routes; reviewer/actor from session; route-enumeration test checks every documented route → 401 |
| H4 | Input validation, limits, security headers, JSON error handler | aiops/api/main.py, aiops/api/security.py | H3 | pydantic `Field` limits, `Query(ge,le)`, ID patterns, body-size middleware, CSP & friends, safe `Last-Event-ID` parse | CSP breaking charts (inline styles) | malformed/oversized input → 4xx, never 500; headers present | pytest | VERIFIED | `SecurityMiddleware` (CSP, nosniff, DENY, no-referrer, no-store, 64 kB body limit), 422 handler without input echo, JSON 500 handler, bounded queries, id pattern, safe Last-Event-ID |
| H5 | Login page + auth state + protected routes + logout in the dashboard | dashboard/src/auth.tsx (new), pages/Login.tsx (new), api.ts, App.tsx, index.css | H2, H3 | React context; `/api/auth/me` on load; redirect to `/login` with return path; 401 anywhere → back to login with message | redirect loops; lost CSRF token after refresh (re-read from `/me`) | spec in section 6 of the brief: validation, show/hide password, loading, errors, keyboard, mobile | tsc, lint, build, browser E2E | VERIFIED | `auth.tsx` + `authContext.ts`, `pages/Login.tsx`, protected routes, logout, 401 → sign-in with message, "server unavailable" retry screen; browser E2E (see C) |
| H6 | UI/UX pass over all pages | dashboard/src/** | H5 | shared loading/error/empty states, keyboard-accessible rows, focus styles, skip link, page titles, 404 page, role-aware controls, success feedback, mobile nav with user menu | regressions in working pages | every page has the 3 states; works at 375 px; no console errors | browser E2E at desktop + mobile, lint, build | VERIFIED | `components/States.tsx` (loading/error/empty/not-found/notice), page titles, skip link, focus-visible, row links, busy states, role-aware controls, success notices, 404 route, mobile top bar, WCAG AA colour fixes; browser E2E |
| H7 | Tests: auth, authorization, security regressions; update existing API tests for auth | tests/test_auth.py, tests/test_security.py (new), tests/conftest.py, tests/test_data_and_api.py, tests/test_live.py | H2–H4 | TestClient against an isolated SQLite DB | slow live test | all pass | `pytest tests -q` | VERIFIED | `tests/test_security.py` (47), `tests/auth_helpers.py`, existing API/live tests sign in and check reviewer/started_by/XSS/Last-Event-ID; 95/95 with pipeline tests |
| H8 | Documentation: PROJECT.md, MANUAL_RUN_GUIDE.md, COMPARE.md, CLAUDE.md, README.md pointers | *.md | H2–H7 | consolidate rather than duplicate; mark superseded docs | stale claims | every command in the run guide executed once | follow the guide | VERIFIED | CLAUDE.md, PROJECT.md (40 sections), MANUAL_RUN_GUIDE.md, COMPARE.md, README.md, dashboard/README.md; superseded docs marked; run-guide commands executed (except venv re-creation, full data rebuild, MySQL/Docker; marked) |
| H9 | Final verification and report | IMPLEMENTATION.md | all | full test suite, build, clean start, browser walkthrough | – | checklist in section C all observed | – | VERIFIED | full suites, lint, build, secrets scan, browser E2E (E1–E20), running server health OK |

Plan review before implementing: no task introduces a new framework or dependency (scrypt, secrets, hmac are in the standard library; no `python-multipart` needed because login takes JSON; no frontend test runner exists, so dashboard verification is `tsc` + ESLint + build + browser E2E). H3 must keep the SSE stream working: `EventSource` sends cookies on same-origin requests, so cookie auth suffices for GET streams. The Vite dev server proxies `/api`, so cookies stay same-origin in development too.

---

## C. Testing and verification

| Test | Type | Expected | Actual | Result | Notes |
|---|---|---|---|---|---|
| Baseline `pytest tests -q` | unit + integration | all pass | 21 passed (144 s) | PASS | before P12 |
| Baseline `npm run lint`, `tsc -b` | static | clean | clean | PASS | before P12 |
| `pytest tests/test_security.py` | unit + integration + security | all pass | 47 passed (11 s) | PASS | first run failed 1: route enumeration found 0 routes because FastAPI 0.143 nests included routers; test now enumerates the OpenAPI schema |
| `pytest tests -q` after H1–H4 | full suite | all pass | 68 passed (64 s) | PASS | existing API + live tests now sign in as an engineer |
| `npm run lint`, `tsc -b`, `npm run build` after H5/H6 | static + build | clean | clean; build 4–6 s | PASS | one lint warning (hook exported from a component file) fixed by moving `usePageTitle` to its own file |
| E1 Deep link while signed out | E2E (browser, :8000) | redirect to /login, then back to the link | `/incidents/INC-9f617717ea` → `/login` → after sign-in back on the incident | PASS | |
| E2 Empty submit | E2E | inline messages, fields marked invalid, focus on first | both messages, red borders, focus on e-mail | PASS | |
| E3 Invalid e-mail format | E2E | format message | "Enter an e-mail address like name@example.com." | PASS | |
| E4 Show/hide password | E2E | toggles, `aria-pressed` | text visible, button "Hide" | PASS | |
| E5 Wrong password | E2E | generic error, password cleared | "Incorrect e-mail address or password." | PASS | |
| E6 Valid sign-in (engineer) | E2E | session cookie, user box | name, e-mail, role badge, Sign out | PASS | |
| E7 Keyboard-only sign-in | E2E | Tab + Enter work | signed in as viewer, returned to `/live` | PASS | |
| E8 Refresh on protected page | E2E | stays signed in | `/evaluation` reload kept the session | PASS | |
| E9 Replay (engineer, CSRF POST) | E2E | spinner, then incident page | RE1-OB__checkoutservice_cpu__1 → INC-ca9ed06236, checkoutservice 100%, CPU saturation | PASS | |
| E10 Approve with HTML payload in comment | E2E | success notice; payload shown as text; reviewer = signed-in user | notice shown; text rendered literally; "approved by demo.engineer@example.com" | PASS | |
| E11 Sign out | E2E | notice, protected pages redirect, API 401, cookie not readable by JS | all observed (`document.cookie` empty) | PASS | |
| E12 Viewer role | E2E | replay/live start disabled with explanation; direct POST 403 | disabled + message; POST with valid CSRF → 403 "Your role (viewer)…" | PASS | |
| E13 Mobile 375 px | E2E | no horizontal page scroll; nav usable | scrollWidth 375 = viewport; top bar with role + Sign out; table scrolls inside its card | PASS | |
| E14 Not-found states | E2E | friendly page per type | unknown incident / live session / route each show a not-found card with a way back | PASS | |
| E15 Session revoked server-side while page open | E2E | next request → sign-in with message | "Your session has expired. Please sign in again." | PASS | |
| E16 Repeated failed sign-ins | E2E | lockout message | 6th attempt 429, `Retry-After: 900`; UI alert "Too many failed sign-in attempts…" | PASS | |
| E17 API down, page reload (dev proxy) | E2E | not a misleading sign-in page | **FAILED first**: user sent to /login with "The server hit an unexpected error". Fixed (`unavailable` auth state + proxy-vs-API error detection); re-run shows "Cannot reach the server" with Try again; after restart, Try again restored the same page and session | PASS after fix | regression covered manually only (no frontend test runner) |
| E18 API down while inside the app | E2E | error states, auto-retry | Live page cards show "Cannot reach the API server…"; session list retries every 3 s. **Found**: sidebar kept "API online" because health polling stopped after warm-up; now polls every 30 s | PASS after fix | |
| E19 Live session at 60× | E2E | SSE stream works with cookie auth and CSP | LIVE-a3aa3c7b: incident INC-a794941e7c, checkoutservice 100%, `started by demo.engineer@example.com`, no CSP violations | PASS | |
| E20 Path traversal against the running server | security (curl `--path-as-is`) | never the file | 4 variants → dashboard index.html | PASS | |
| Contrast check (WCAG AA 4.5:1) | a11y (computed) | ≥ 4.5 | dark-mode primary button was **2.68** (white on #6b9cff) → 6.98 with `--on-accent`; light approve 4.32 → 5.31; warning text 3.64 → 5.24 | PASS after fix | |
| Run-guide commands | manual | as documented | imports ok; 736 cases; `npm install` ok (npm 11 `allow-scripts` warning noted in guide); account CLI create/list/set-password/set-role/disable/enable/unknown-account error; bad integer env var → clear exit message | PASS | venv re-creation, `build_all`, MySQL, Docker not re-run (marked in the guide) |
| `pytest dataset_pipeline/tests` after archive-path change | regression | 27 pass | 27 passed (19 s); new paths byte-identical to the old absolute ones on this machine | PASS | |
| `pytest tests dataset_pipeline/tests` (one call) | full regression | all pass | **FAILED first**: 3 collection errors, `from conftest import …` resolved to `dataset_pipeline/tests/conftest.py`. Fixed by moving helpers to `tests/auth_helpers.py`; then **95 passed** (73 s) | PASS after fix | |
| Secrets scan | security | no secrets outside ignored files | generated test passwords only in git-ignored `artifacts/local_test_accounts.txt`; no keys/tokens in source; no logging of passwords/tokens | PASS | `docker-compose.yml` keeps its documented dev-only MySQL passwords |

---

## D. Audit findings, risk matrix and issues (H0, 2026-11-02)

How the audit was done: read every backend module that handles requests (`aiops/api/main.py`, `aiops/db/*`, `aiops/service/pipeline.py`, `aiops/live/manager.py`, `aiops/data/loader.py`, `aiops/config.py`), all dashboard sources, `vite.config.ts`, the tests and the docs; ran the test suite, ESLint and `tsc`; probed the API in-process with FastAPI's TestClient on a throw-away SQLite DB.

### Audit summary

| Area | Current state | Problem | Severity | Proposed solution |
|---|---|---|---|---|
| Security | FastAPI serves the built SPA with a catch-all `/{path}` that returns `DIST / path` if it is a file | **Path traversal**: `GET /..%2f..%2fREADME.md` returned the repo README (reproduced). Any file readable by the process (DB, `.venv/pyvenv.cfg`, user files) can be downloaded | **Critical** | H1: resolve and require the path to stay inside `dashboard/dist` |
| Authentication | None. No users table, no login, no sessions | Anyone who can reach port 8000 can read incidents, replay cases, start live sessions and approve actions | **Critical** (for any non-local deployment) | H2 |
| Authorization | None; approval body carries a free-text `reviewer` | Reviewer identity in the audit trail can be spoofed by any caller | High | H3: reviewer = signed-in user; engineer role for approvals |
| Backend validation | pydantic models without limits; `limit` query params unbounded (negative accepted) | 100 kB reviewer string accepted; `limit=-1` accepted; `Last-Event-ID: abc` would raise → 500 | Medium | H4 |
| Backend errors | Unhandled exceptions → plain-text 500 | Inconsistent error format for the client | Low | H4: JSON handler, details only in server log |
| Security headers | none (no CSP, X-Frame-Options, nosniff, Referrer-Policy) | Clickjacking / MIME sniffing defences missing | Medium | H4 |
| CORS | `localhost:5173` allowed, no credentials | Not needed (Vite proxies `/api`), harmless | Low | keep, make configurable |
| Request size | no limit | Large JSON bodies are parsed in memory | Low | H4: 64 kB limit on `/api` bodies |
| Database | SQLAlchemy ORM only (no raw SQL → no SQL injection found); SQLite, `create_all` at start | No users/sessions tables; no migrations tool (new tables are created automatically, existing ones untouched) | Low | H2 adds tables via `create_all` (additive, no data migration) |
| UI/UX | Clean, consistent CSS tokens, dark mode, responsive at 720 px | No login/logout; errors shown as `Error: 404 Not Found`; inconsistent "Loading…" text; clickable table rows not keyboard-reachable; no focus-visible style; no 404 page; free-text reviewer box; stop button has no busy state; sidebar status hidden on mobile | Medium | H5, H6 |
| Testing | 21 pytest tests (units, leakage, API end to end, live); no frontend tests | No auth/security tests | Medium | H7 |
| Documentation | README, IMPLEMENTATION_PLAN, two PROJECT_STATUS docs, ALGORITHMS, EVALUATION_RESULTS, Word documents | No CLAUDE.md / PROJECT.md / MANUAL_RUN_GUIDE.md / COMPARE.md; two overlapping status docs | Low | H8: create, and mark superseded docs |
| Operations | Starts with `uvicorn`; models warm in background | `.venv/pyvenv.cfg` reset breaks pyarrow (already documented); port conflict (documented) | Low | carry into MANUAL_RUN_GUIDE |
| Secrets | No secrets in code; `docker-compose.yml` has dev-only MySQL passwords | Dev passwords committed in compose file | Low | document as dev-only; override via env |
| Dependencies | requirements.txt with lower bounds; scikit-learn pinned | none urgent | – | – |

### Issues found and fixed during P12

| Issue | Description | Severity | Reproduction | Root cause | Fix | Verified |
|---|---|---|---|---|---|---|
| I1 (R1) | Arbitrary file read through the dashboard fallback route | Critical | `GET /..%2f..%2fREADME.md` returned the README | `DIST / path` used without normalising | resolve + `is_relative_to(dist)` | pytest + curl against the running server |
| I2 (R2/R3) | No authentication; spoofable reviewer | Critical/High | every route 200 anonymously | feature absent | H2/H3 | route-enumeration test, role tests |
| I3 | 422 responses echoed submitted values (could include a password) | Medium | pydantic default error body contains `input` | default handler | custom handler drops `input`/`ctx` | `test_login_input_validation` |
| I4 (R12) | Malformed `Last-Event-ID` → unhandled `ValueError` | Low | code reading | unguarded `int()` | try/except | live API test with `Last-Event-ID: abc` |
| I5 | Unknown `/api/*` paths returned the dashboard HTML | Low | `GET /api/does-not-exist` → index.html | SPA catch-all | JSON 404 route before the SPA | `test_unknown_api_path_is_json_404` |
| I6 | Server-unreachable shown as "signed out / unexpected error" | Medium | E17 | `/me` failure treated like 401; proxy 500 treated like API 500 | `unavailable` auth state; non-JSON 5xx = unreachable | browser E17 re-run |
| I7 | Sidebar kept "API online" during an outage | Low | E18 | polling stopped after warm-up | poll every 30 s | browser E18 |
| I8 | Dark-mode primary buttons 2.68:1 contrast; light approve 4.32; warning text 3.64 | Medium (a11y) | computed ratios | white text on light accent; light tokens slightly too light | `--on-accent` token; darker `--ok`/`--warning` | recomputed ≥ 4.5 |
| I9 | Raw archive paths hard-coded to `D:\Download\Capstone\…` | Medium (ops) | any other clone path | absolute paths in `common.py` | repo-relative defaults + `AIOPS_RAW_DIR` | identical paths here; 27 pipeline tests |
| I10 | Test helpers imported from `conftest` collided with the pipeline's conftest | Low (tests) | one-call run → 3 collection errors | duplicate module name `conftest` | `tests/auth_helpers.py` | 95 passed |

### Open risks (accepted or out of scope)

| Risk | Severity | Why open | Mitigation / next step |
|---|---|---|---|
| Sign-in limiter and live sessions are per process | Medium | single-worker design | run one worker; shared store (Redis) if scaling |
| No MFA / SSO / account UI / self-service reset | Medium | not in scope; CLI only | documented; future work |
| No automated frontend tests | Medium | no runner in the project; adding one needs approval of a new dependency | manual E2E recorded (E1–E20); Playwright suggested |
| `Secure` cookie flag off by default | Medium in production | localhost runs over HTTP | `AIOPS_COOKIE_SECURE=1` behind HTTPS (documented) |
| Client IP behind a reverse proxy is the proxy's IP | Low | `X-Forwarded-For` deliberately not trusted | configure uvicorn `--proxy-headers` only behind a trusted proxy |
| Dev-only MySQL passwords in `docker-compose.yml` | Low | dev convenience | documented; override before shared use |
| LLM path unevaluated | Medium (research) | no API key | template mode used for all results |

### Failure analysis (risk matrix)

Likelihood/impact: H = high, M = medium, L = low. "Repro" = reproduced safely before fixing.

| ID | Scenario | Component | Likelihood | Impact | Severity | Repro | Fix (task) | Regression test |
|---|---|---|---|---|---|---|---|---|
| R1 | Encoded `../` in a URL reads arbitrary files | SPA fallback | H | H | Critical | yes, README returned | H1 | `test_security::test_spa_path_traversal` |
| R2 | Direct API calls without any authentication | all routes | H | H | Critical | yes (every route 200) | H2/H3 | route-enumeration test |
| R3 | Spoofed reviewer name on approvals | decision API | M | H | High | yes (body field) | H3 | reviewer comes from session |
| R4 | Brute-force / repeated logins | login | M | H | High | n/a before H2 | H2 rate limit | 429 test |
| R5 | Account enumeration via different errors or timing | login | M | M | Medium | n/a | H2 same message + dummy hash | test |
| R6 | Forged, modified, expired or logged-out session token reused | session check | M | H | High | n/a | H2 hashed token lookup, expiry, revocation | tests |
| R7 | Cross-site request forging an approval | POST routes | L (SameSite) | H | Medium | n/a | H2/H3 SameSite=Strict + CSRF header | 403 test |
| R8 | Viewer approves or starts sessions | authorization | M | M | Medium | n/a | H3 role check on backend | 403 test |
| R9 | SQL injection in email/IDs | ORM queries | L | H | Medium | tried: ORM parameterises | keep ORM; ID patterns | test with `' OR 1=1 --` |
| R10 | Stored XSS through comment / log snippets | dashboard | L | H | Medium | React escapes text; no `dangerouslySetInnerHTML` (grep) | CSP as defence in depth | test that payload is returned as plain JSON |
| R11 | Oversized / malformed bodies, bad types, negative limits | API | M | L | Low | yes (`limit=-1` → 200, 100 kB string accepted) | H4 | tests |
| R12 | Bad `Last-Event-ID` header crashes the stream | SSE | L | L | Low | code reading (`int()` unguarded) | H4 | test |
| R13 | Double-click on Approve / Replay / Stop | dashboard | M | L | Low | Approve/Replay disabled while busy; Stop not | H6; backend already returns 409 on a second decision | existing 409 test |
| R14 | API down / slow / empty response | dashboard | M | M | Medium | errors shown as raw strings | H5/H6 error states with retry | browser E2E |
| R15 | Session expires while a page is open | dashboard | M | L | Low | n/a | H5: any 401 → login with message, return path kept | browser E2E |
| R16 | Direct navigation / refresh on a protected route | dashboard | H | L | Low | n/a | H5: `/me` check before rendering routes | browser E2E |
| R17 | `.venv/pyvenv.cfg` reset → pyarrow missing → 500 | operations | M | H | Medium | happened on 23 Oct | documented; `/api/health` shows `pyarrow:false` | existing |
| R18 | Port 8000 already in use / wrong working directory | operations | M | L | Low | known | MANUAL_RUN_GUIDE troubleshooting | – |
| R19 | Concurrent decisions on one recommendation | DB | L | M | Low | second decision → 409 (status check inside the transaction) | keep | existing test |
| R20 | Logs exposing secrets | logging | L | H | Medium | grep: no passwords/tokens logged | H2: never log passwords or tokens; audit stores user id/email only | review + test |

---

## E. Architecture decisions

| Date | Decision | Alternatives considered | Reason | Consequences |
|---|---|---|---|---|
| 2026-11-02 | Own small auth module (scrypt + DB sessions + HttpOnly cookie) | JWT in localStorage; OAuth/OIDC provider; `passlib`/`bcrypt`/`fastapi-users` | No auth existed, so this is not a second system. Standard library only (this laptop blocks some native wheels). Server-side sessions can be revoked on logout; an HttpOnly cookie is not readable by scripts | Sessions live in the DB; rate limiter is per-process |
| 2026-11-02 | No self-registration; admin CLI creates accounts | public sign-up page | An incident console with approval rights should not accept anonymous sign-ups; the brief forbids UI for features that do not exist | Login page says accounts come from an administrator |
| 2026-11-02 | Two roles: `viewer` (read) and `engineer` (replay, live, approve) | single role; full RBAC | Matches the human-in-the-loop design (approval is the sensitive step) with minimal complexity | Role enforced on the backend; UI hides controls |
| 2026-11-02 | CSRF: SameSite=Strict cookie + `X-CSRF-Token` header (token stored with the session, returned by login and `/me`) | SameSite only | Defence in depth; costs one header | API clients must send the header on POSTs |

---

## F. Timeline

| Time (IST) | Task | Files | Summary | Tests | Result | Remaining concerns |
|---|---|---|---|---|---|---|
| 2026-11-02 16:00 | H0 | CLAUDE.md, IMPLEMENTATION.md | Audit, baseline runs, risk matrix, plan | pytest 21/21, lint, tsc | PASS | R1 critical, fix first |
| 2026-11-02 16:15 | H1–H4, H7 (backend) | aiops/config.py, aiops/db/models.py, aiops/auth/*, aiops/api/security.py, aiops/api/main.py, aiops/live/{manager,session}.py, aiops/service/pipeline.py (`_audit` → `audit`), tests/* | Path traversal closed; scrypt accounts + DB sessions + CSRF + rate limit + admin CLI; all `/api` routes behind sign-in, writes need engineer + CSRF; validation limits, security headers, JSON errors; live sessions record who started them | pytest 68/68 | PASS | dashboard does not sign in yet (H5): the API now answers 401 to the old UI |
| 2026-11-02 16:30 | H5, H6 | dashboard/src: api.ts, auth.tsx, authContext.ts, usePageTitle.ts, App.tsx, main.tsx, types.ts, index.css, components/States.tsx, pages/{Login,Incidents,IncidentDetail,Live,Evaluation}.tsx; .gitignore | Sign-in page, auth context, protected routes, logout, CSRF header, 401 handling; shared states; accessibility and mobile fixes; role-aware controls; colour-contrast fixes | tsc, lint, build, browser E2E E1–E20 | PASS (2 bugs found and fixed during E2E: E17, E18) | no automated frontend tests (none existed; manual E2E recorded above) |
| 2026-11-02 16:30–16:45 | H8, H9 | CLAUDE.md, PROJECT.md, MANUAL_RUN_GUIDE.md, COMPARE.md, README.md, dashboard/README.md, IMPLEMENTATION_PLAN.md / PROJECT_STATUS_AND_IMPLEMENTATION*.md (superseded notes), dataset_pipeline/src/common.py, tests/auth_helpers.py, tests/conftest.py | Documentation written and cross-checked against code and `artifacts/eval/*.json` (found 89.2% vs exact 89.1% fault-type rounding in the IEEE paper, and 81.2% vs exact 81.1% runbook hit@1 in EVALUATION_RESULTS.md; new docs use the exact values); archive paths made portable; test-helper collision fixed | run-guide commands, pipeline tests 27/27, full 95/95, lint, build, secrets scan | PASS | see Open risks |

---

### 2026-11-27: environment fix (Windows Smart App Control)

| Time (IST) | Change | Result |
|---|---|---|
| 2026-11-27 | A Projects-workspace feature (P13) was built and then **reverted at the owner's request**; the code is back to the 2026-11-02 state (backup of the reverted work kept outside the repository). | – |
| 2026-11-27 | **Blocker found:** since 2026-11-02 Windows Smart App Control (Code Integrity policy `{0283AC0F-…-8A933130CAD6}`) blocks DLLs of pandas 3.0.6, scikit-learn 1.6.1, torch 2.14.1, faiss-cpu 1.15.1 and regex 2026.9.29 in `.venv`, so the API could not start and every test failed at import. No security setting was changed. | API exited with `ImportError: DLL load failed … Application Control policy has blocked this file` |
| 2026-11-27 | **Fix:** replaced the blocked packages with copies the policy accepts: pandas **2.3.3** (+pytz), scikit-learn **1.6.0**, torch **2.14.0+cpu**, regex **2025.11.3**, faiss-cpu 1.15.1 reinstalled. Each candidate was first tested in a scratch folder, then in place; requirements.txt, CLAUDE.md, README.md and MANUAL_RUN_GUIDE.md updated. | all imports OK; saved detector/RCA/fault models load (scikit-learn shows only `InconsistentVersionWarning` 1.6.1→1.6.0); `pytest tests dataset_pipeline/tests`: **95 passed** (same as 2026-11-02); API `/api/health` status ok; browser replay of `RE2-OB__checkoutservice_cpu__1` → checkoutservice 99.8 %, CPU saturation, `scale_out` proposed |

Remaining risk: Smart App Control verdicts change over time and differ between copies of the same file; if a library is blocked again, see MANUAL_RUN_GUIDE.md §13.

### 2026-11-27: P13 Projects workspace restored, P14 dataset-variant projects

**P13 (restored at the owner's request).** The Projects workspace built earlier the same day (projects, datasets with content validation and preview, files and links, technologies, tasks, Markdown documentation with revisions, members/roles, trash and recovery; 67 tests in `tests/test_projects.py`) was restored from the backup taken before the revert, together with the API change that lets the server start without the analysis stack (lazy imports; 503 with the reason).

**P14 goal.** Every dataset variant as its own project, the original AI Incident Response project preserved, strict per-project data isolation; backed up on GitHub first.

| ID | Task | Status | Result / evidence |
|---|---|---|---|
| K0 | Inspect repository, Git state, secrets | VERIFIED | no commits, no remote, no `gh`; secret scan clean (only documented dev MySQL passwords in docker-compose.yml) |
| K1 | Inventory archives and variants (read-only) | VERIFIED | 9 source archives, 9 distinct variants, no duplicate archives (SHA-256), all CRC-checked OK; `RE2-OB/` folder = partial extraction; one same-experiment duplicate trial inside `RE2-OB.zip` (see docs/ALL_DATASET_PROJECT_INVENTORY.md) |
| K2 | GitHub backup | VERIFIED | branch `backup/before-dataset-project-separation`, commit `36ad1d6` pushed to github.com/K092005/ai-incident-response-engineer; ref and commit page checked |
| K3 | Stop tracking non-essential files (owner's choice) | VERIFIED | 24 files untracked (office documents, `LS/`, superseded status docs, `CLAUDE.md`, `.claude/`), kept on disk, added to `.gitignore` |
| K4 | Data model: project kind/family/variant/application/modalities/processing status/stats; `incidents.project_id` | VERIFIED | additive migration `_add_missing_columns` (tested on a copy of the real DB: 30/30 incidents kept, `project_id` NULL = original) |
| K5 | Project-aware pipeline, retrieval, API | VERIFIED | `process_case(project_id, knowledge_sources)`, `KnowledgeBase.search(sources=…)`, agent state `knowledge_sources`; incident list/detail/timeline/graph/decision scoped by project membership; `/api/projects/{id}/analysis|topology|knowledge|history`, case replay |
| K6 | CLI `python -m aiops.projects inventory|setup|analyse` | VERIFIED | original project + 9 variant projects created from the real files; per-variant files cut from the combined dataset (rows of that variant only); archive links with size/entries/integrity/SHA-256; validation report per project; idempotent re-run |
| K7 | Dashboard: cards (family, variant, modalities, cases, archives, records, processing status), filters (type, family, processing status), Analysis tab | VERIFIED | browser: cards, Analysis tab, case replay with double-click guard, dependency graph (observed vs documented), knowledge search limited to the variant, history; no console errors |
| K8 | Isolation and failure tests | VERIFIED | `tests/test_variant_projects.py` 25 tests (see C) |
| K9 | Processing per project | VERIFIED | 3 test cases per variant analysed (27 runs + 1 browser run); 0 incidents in a foreign project; original project still 30 incidents |
| K10 | Feature branch commit + push | see below | |

**Bugs found and fixed in P14**

| Bug | How found | Root cause | Fix |
|---|---|---|---|
| Incidents of a project deleted during processing were not removed | code review while writing the test | the deletion ran in the same transaction as the error that was raised afterwards, so it was rolled back | commit the clean-up first, raise afterwards; test `test_project_deleted_during_processing_discards_its_results` |
| `open_incident` would receive `project_id` twice (TypeError) | review of the patch before applying it | audit detail and parameter used the same name | `open_incident` adds `project_id` to the audit detail itself |
| Avatar initials "R·" for variant projects | browser | the middle dot counted as a word | variant projects show their code (e.g. `3TT`), words without letters/digits are skipped |
| Case table buttons clipped at narrow widths | browser | long telemetry text and button labels | compact `M L T` column with tooltip, shorter labels |
| Dashboard build failed (`rollup.win32-x64-msvc.node` blocked by Smart App Control) | build | native Rollup binary blocked; fresh copy also blocked | `rollup` aliased to `@rollup/wasm-node` (official WebAssembly build, same version 4.64.3) in `dashboard/package.json` |

**Shared on purpose (documented limitation).** Variant projects use the detection/RCA models trained once on the train split of all variants, the application's documented topology inside the RCA engine, and the general runbooks/application notes. Their data, cases, incidents, files, past-incident retrieval, dependency view and history are per project. Per-variant retraining is not implemented (trainers write one global model set; RE3 variants have ~18 training cases each).

**Tests (2026-11-27):** `pytest tests dataset_pipeline/tests` → **187 passed** (95 earlier + 67 Projects + 25 variant isolation); dashboard `tsc`, ESLint and `vite build` clean; `setup` re-run idempotent (10 projects, 91 files before and after).

### 2026-11-27: P15 project-wise incident management (plan; branch `feature/project-incident-management`, local until the owner approves)

Backup first: branch `backup/before-phase-15-incidents`, commit `d4ddd9c` (includes the owner's uncommitted `faults.ts` / ProblemSummary change), pushed and verified.

**Problems found in the existing code before starting (fixed in P15)**

| # | Problem | Why it matters |
|---|---|---|
| F1 | `purge_project` deletes a variant project but leaves its incidents (dangling `project_id`) | orphaned records; violates isolation and the "deleting a project handles its records" rule |
| F2 | P14 "Re-run" replays a case and stores a second, identical set of incidents | duplicate incidents for the same underlying event |
| F3 | Pipeline sets `AWAITING_APPROVAL` even when the recommendation needs no approval (low-risk, read-only) | status says "waiting for a human" when nothing is waiting |
| F4 | Statuses `RCA_READY/APPROVED/REJECTED` do not match the required lifecycle; approval is shown as the end state | an approved dry run is not a resolution |
| F5 | `ProblemSummary` (owner's change) shows a softmax score as "confidence" and uses undefined CSS classes | uncalibrated number presented as confidence; unstyled card |
| F6 | `/api/incidents` without `project_id` lists only the original project (P14 decision) | P15 needs a global list; keep the original-only view as `project_id=original` |

**Decisions, with the counter-argument considered**

| Decision | Why | Counter-argument and answer |
|---|---|---|
| Lifecycle `DETECTED → OPEN → INVESTIGATING → ROOT_CAUSE_IDENTIFIED → AWAITING_APPROVAL → REMEDIATING → RESOLVED`, plus `FALSE_POSITIVE`, `REOPENED`, `CLOSED`; legacy values mapped on read (`RCA_READY→ROOT_CAUSE_IDENTIFIED`, `APPROVED→REMEDIATING`, `REJECTED→ROOT_CAUSE_IDENTIFIED`) | spec; old rows of the original project stay untouched | "Why not rewrite old rows?" Rewriting the original project's data is avoidable risk; mapping is exact and reversible |
| `AWAITING_APPROVAL` and `REMEDIATING` can only be reached through the pipeline/approval; `RESOLVED` needs a human with a resolution note | "never resolved just because the AI recommended" | "Isn't REMEDIATING misleading when nothing is executed?" Yes, so the UI says "remediating (dry run recorded; apply and verify, then resolve)" |
| Status changes, comments, owner changes and investigation runs go to the existing `audit_log` | one activity stream, already per incident | "Separate tables would be cleaner." A second history store would duplicate the audit trail; audit rows already carry actor + timestamp |
| Incident title and problem description are computed from stored rows on read, not stored | always consistent with the latest RCA; no backfill for old rows | "Search by title in SQL then needs Python." Accepted: lists are hundreds of rows; documented as a scaling limit |
| No "high" severity card: the documented rules have `critical/warning/info` only | do not invent a severity level | the spec asks for "high-severity"; the card is labelled *Warning* with the rule in its tooltip |
| Two clocks in the timeline: telemetry time (2023–24 recordings) vs processing time (now) | replayed data: mixing them would put "incident created" years after "first anomaly" | "One timeline is simpler." It would be wrong; both are shown, labelled |
| RCA score shown as "relative score (not calibrated)" | softmax over candidates is not a probability | spec: "confidence only if calibrated" |
| `/api/incidents/{id}/timeline` stays the telemetry chart; the lifecycle timeline is `/api/incidents/{id}/lifecycle` | do not break the existing chart API | naming is slightly confusing; documented in API_DOCUMENTATION.md |
| Re-investigation re-runs detection on the incident's own case and replaces the RCA/investigation; the previous result is kept in the audit trail | deterministic, uses only that project's case + project-scoped retrieval | "Why not keep every investigation as rows?" The 1-1 tables are used by the existing page; the snapshot in the audit trail keeps the history |
| Project workspace sections grouped (Data / Analysis / Project) instead of 16 flat tabs | spec lists 10 sections + existing 6; flat tabs would be unusable on small screens | sections without data for a project type are hidden, not shown empty |

**Result (2026-11-27, status VERIFIED)**

| Task | Status | What was done |
|---|---|---|
| Backend: lifecycle, scope, read/write services, reports, API router | VERIFIED | `aiops/incidents/{lifecycle,views,service,report,__main__}.py`, `aiops/api/incidents.py`; incident routes moved out of `main.py` |
| DB | VERIFIED | `incidents.project_id` FK (ON DELETE CASCADE) + `owner, updated_at, resolved_at, resolution_note`; index on `start_time`; additive migration also creates later-declared indexes (checked on a copy of `artifacts/aiops.db`, idempotent) |
| Dashboard | VERIFIED | `IncidentList` (global + project), `IncidentDetail` sections A–I, grouped workspace with Data processing / Anomaly detection / Incidents / RCA / Dependency graph / AI investigation / Reports / Settings, `ReplayCase` shared component |
| Tests | VERIFIED | `tests/test_incidents.py` 24 functions (30 cases); full suite 190 + 27 passed |
| Browser E2E | VERIFIED | global + project lists, details, re-investigation, status change to Resolved, all workspace sections, phone width; screenshots in `docs/screenshots/` |
| Docs | COMPLETED | `docs/PROJECT_DOCUMENTATION.md`, `SYSTEM_ARCHITECTURE.md`, `DATABASE_DOCUMENTATION.md`, `API_DOCUMENTATION.md`, `ROOT_CAUSE_ANALYSIS.md`, `RAG_AND_AGENTIC_AI.md`, `TESTING_AND_BUG_REPORT.md`, `USER_MANUAL.md` |

**Further problems found while building and testing (all fixed; details in docs/TESTING_AND_BUG_REPORT.md)**

| # | Problem | Fix |
|---|---|---|
| F7 | approving a read-only diagnostic moved the incident to Remediating | only non-read-only actions |
| F8 | a resolved incident kept an approvable recommendation | closing withdraws open recommendations; decisions on closed incidents → 409. My first version compared the *previous* status; the new test caught it |
| F9 | original-project graph counted 0 observed edges (`origin="both"` not counted) | counted and labelled `configured+observed` |
| F10 | original-project incidents returned `project_id: null` (no link to the workspace) | summary keeps the original project's id |
| F11–F13 | flat dependency graph, tabs hiding the active section, table wider than the page | force layout, wrapping groups, project shown under the title |
| F14 | new index migration failed on an old-schema table | index created only when its columns exist (caught by `test_additive_migration_keeps_existing_rows`) |
| F5 (rest) | template explainer still said "confidence" | "relative score … not a calibrated probability" |

**UI revision (2026-11-27, owner feedback "too shabby")**: the incident page returned to the original card layout (telemetry; root cause ranking | supporting evidence; dependency graph; AI investigation | recommended action; audit trail | evaluation check). The P15 extras moved into drop-downs (*Manage incident*, *Problem description*, *Incident lifecycle*, plus small drop-downs inside the cards); no data was removed. Two more fixes: the evidence list shows 6 items and expands on request, and the graph picks a tree layout for ≤ 20 services and a force layout above that, because Train Ticket incident graphs were a flat line. Lint and build clean; checked in the browser on a Train Ticket and an Online Boutique incident.

**P16 account self-service (2026-12-01, owner request "change password or forget password … simplest demo password")**: `POST /api/auth/password` (any signed-in role + CSRF; current password required; wrong guesses count towards the sign-in limit, 429 after 5; other sessions revoked, current one kept; audit `password_changed` / `password_change_failed`), `service.change_own_password`, dashboard *Change password* dialog under the user name (`components/ChangePassword.tsx`), *Forgot password?* dialog on the sign-in page that explains the administrator reset and shows the `set-password` command (no e-mail reset: without a mail server a self-service reset would let anyone take over any account). Demo accounts `demo.engineer@example.com` and `demo.viewer@example.com` got a simple password (recorded in the git-ignored `artifacts/local_test_accounts.txt`; policy minimum of 10 characters unchanged). Tests: 2 new (`test_self_service_password_change`, `test_password_change_guessing_is_rate_limited`); `pytest tests/test_security.py` 49 passed; full `pytest tests`: first run 1 failed (`test_case_store_has_no_ground_truth`, transient ImportError of a native library on this laptop; passes alone), rerun **192 passed**; `pytest dataset_pipeline/tests` 27 passed; ESLint + build clean. Browser check on :8001: forgot dialog, sign-in with the demo password, mismatch and wrong-current-password errors, successful change (still signed in, toast), changed back. Status: VERIFIED, not committed until the owner approves.

**Open:** 23 incidents in the development DB were stored as Awaiting approval by the pre-F3 pipeline. `python -m aiops.incidents repair-statuses` lists them; `--apply` fixes them with audit entries. Not run: the owner decides.

## G. Next steps (priority order)

1. Optional: add Playwright end-to-end tests for sign-in, replay, approve and sign-out (needs a new dev dependency; ask first).
2. Before any shared deployment: HTTPS + `AIOPS_COOKIE_SECURE=1`, MySQL, change compose passwords, one API worker.
3. Correct the 0.1-point rounding in the IEEE paper (fault type 89.1%) and in `aiops/eval/report.py` output (runbook hit@1 81.1%).
4. Research items from PROJECT.md §32 (PrometheusFeed, LLM evaluation, calibration, log-sequence model).
5. Commit the P12 work when the team is ready (nothing has been committed yet).
