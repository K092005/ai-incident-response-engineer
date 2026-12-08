# AI Incident Response Engineer

**Anomaly detection, incident correlation and root cause analysis for microservices, with retrieval-augmented, human-approved remediation advice.**

This is the main explanation of the project for developers, evaluators, interviewers and users. Implemented behaviour is described as it is; planned work is always labelled **Planned**. Numbers come from [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) (150 held-out test cases) unless stated otherwise. Setup is in [MANUAL_RUN_GUIDE.md](MANUAL_RUN_GUIDE.md); algorithm details are in [ALGORITHMS.md](ALGORITHMS.md); comparisons with alternatives are in [COMPARE.md](COMPARE.md); progress and test logs are in [IMPLEMENTATION.md](IMPLEMENTATION.md).

---

## 1. Project title

AI Incident Response Engineer: Agentic AIOps for Anomaly Detection and Root Cause Analysis in Microservices.
Team: Krishna Singh, Mansi Bagal, Pranav Raikar; guide: Prof. Pranali Kosamkar (School of Computer Science and Engineering, Dr. Vishwanath Karad MIT World Peace University, Pune).

## 2. Executive summary

When one microservice fails, its callers slow down and alerts fire across the whole system; an on-call engineer must work out by hand which service started it. This system automates that triage. It ingests metrics, logs and traces; detects anomalies with five detectors; groups related alerts into incidents; ranks the services most likely to be the root cause with cited evidence; retrieves the matching runbook and similar past incidents; and has an agent propose one allowlisted action, which a signed-in engineer approves or rejects. Approval is recorded as a dry run; nothing is executed against infrastructure.

It is evaluated on the public **RCAEval** benchmark (736 fault-injection cases on three applications). On 150 held-out test cases: detection recall 94% with a 6% false-alarm case rate; the true root cause ranked first in **91.3%** of cases when the fault time is given and **82.7%** end to end; in live (streamed) mode, an incident opens a median **112 s** after the fault and the root cause is ranked first in **84.7%** of cases one minute later.

## 3. Problem statement

Given the telemetry of a running microservice application, detect fault-induced anomalies early with few false alarms, group the resulting alerts into incidents, identify the service and type of fault that started each incident, and present the result with verifiable evidence and a safe next step that a human approves.

## 4. Existing problems in the target domain

- **Alert storms.** A single fault produces many alerts in many services; in this benchmark an average of 18.6 raw alerts per case.
- **Symptoms are not causes.** The service with the loudest alarm is often a victim of a slow dependency.
- **Single-signal tools.** Metric-only or log-only detectors miss faults visible in another signal (Sock Shop has no traces; RE1 has metrics only).
- **Opaque scores.** Many research RCA methods output a ranking without the evidence behind it.
- **Unsafe automation.** Letting a model act on production infrastructure without review is risky; LLMs can also state facts that are not in the data.

## 5. Proposed solution

A pipeline of explainable stages, each evaluated separately, and an agent that only explains and proposes:

```
metrics + logs + traces
  → anomaly detection (5 detectors; 2 may open incidents)
  → incident correlation (dedup + union-find over time and dependency-graph distance)
  → root cause analysis (ranked candidates, propagation path, cited evidence E1…En, fault type)
  → knowledge retrieval (runbooks, application notes, past incidents)
  → investigation agent (LangGraph: explain, choose one allowlisted action, grounding + safety checks)
  → signed-in engineer approves or rejects (dry run, audit-logged)
```

## 6. Project objectives

1. Detect injected faults within 5 minutes with a low false-alarm rate, tuned on a validation split only.
2. Compress alert storms into a few incidents.
3. Rank the true root-cause service first more often than standard baselines (N-sigma, BARO-style, PageRank).
4. Explain every ranking with evidence that can be checked.
5. Recommend a safe, appropriate action and keep a human in the loop.
6. Run in batch and as a live stream without looking into the future.
7. Provide a secure, usable dashboard with sign-in and role-based permissions.

## 7. Target audience

Site-reliability and on-call engineers, platform/DevOps teams, AIOps researchers who need a reproducible pipeline on a public benchmark, and evaluators of the capstone.

## 8. User personas

| Persona | Goal | What they use |
|---|---|---|
| **Asha, on-call SRE** (role `engineer`) | Find the faulty service fast at 3 a.m. and act safely | Live monitoring, incident page, approve/reject |
| **Ravi, engineering manager** (role `viewer`) | See what happened and who approved what | Incident list, audit trail, evaluation page (read only) |
| **Dr. Mehta, evaluator / researcher** | Check claims against ground truth | Evaluation page, "Reveal injected fault", EVALUATION_RESULTS.md, tests |
| **Administrator** | Manage accounts | `python -m aiops.auth` CLI |

## 9. Major features

| Feature | Status |
|---|---|
| Unified data pipeline over 9 RCAEval archives (736 cases) | Implemented |
| Five anomaly detectors with validation-tuned thresholds | Implemented |
| Alert correlation into incidents | Implemented |
| Root cause ranking with propagation path and cited evidence; fault-type classifier | Implemented |
| Knowledge retrieval (10 runbooks, 3 app notes, 440 past incidents) | Implemented |
| LangGraph investigation agent with template fallback, grounding check, action allowlist, human approval | Implemented (LLM path untested end to end: no API key on the dev machine) |
| Batch replay and live (streamed) replay with SSE | Implemented |
| Dashboard: incidents, incident investigation, live monitoring, evaluation | Implemented |
| Sign-in, sessions, roles, CSRF protection, rate limiting, audit of sign-ins | Implemented (P12) |
| Projects workspace: datasets (validated, profiled, previewable), files and links, technologies, tasks, Markdown documentation, members | Implemented (P13) |
| One isolated project per dataset variant (RE1-OB … RE3-TT) beside the original project; per-project cases, files, incidents, retrieval, dependency view and history | Implemented (P14) |
| Connection to a real cluster (Prometheus/Loki/Jaeger) | **Planned** (`PrometheusFeed` stub with the queries documented) |
| Executing approved actions | **Not planned** for this project (dry run by design) |

## 10. Feature descriptions

- **Replay & investigate.** Choose a recorded case (train/val/test split, source); the whole case runs through the pipeline in seconds and opens the resulting incident.
- **Live monitoring.** A case is streamed as if happening now (1×–60× speed). Every 20 simulated seconds the newly visible telemetry is analysed; incidents appear when the trigger detectors fire, and RCA + agent run a set delay (default 60 s) later.
- **Incident page.** KPIs, telemetry timeline with warm-up/onset/detection markers, root-cause ranking with reason codes and confidence, propagation path, evidence list, all anomaly events, service dependency graph, AI investigation with retrieved documents and agent steps, recommended action with approval, audit trail, and an "evaluation check" that reveals the injected fault on demand.
- **Evaluation page.** Test-split results for detection, RCA (both protocols, per source), live mode, retrieval, agent and correlation, plus the learned evidence weights.
- **Accounts.** E-mail + password sign-in; roles `engineer` (can replay, run live sessions, approve/reject) and `viewer` (read only); accounts created by an administrator.

## 11. Functional requirements

| ID | Requirement | Where |
|---|---|---|
| F1 | Load any of the 736 cases without exposing ground truth to the pipeline | `aiops/data/loader.py`, `labels.py` |
| F2 | Raise anomaly events from metrics, logs and traces | `aiops/detection/` |
| F3 | Group events into incidents | `aiops/correlation/grouping.py` |
| F4 | Rank root-cause candidates with evidence and fault type | `aiops/rca/` |
| F5 | Retrieve runbooks and past incidents | `aiops/knowledge/` |
| F6 | Produce a grounded explanation and one allowlisted action | `aiops/agent/` |
| F7 | Require human approval; record decisions and dry runs | `aiops/service/pipeline.py`, `audit_log` |
| F8 | Stream a case live without look-ahead | `aiops/live/` |
| F9 | Authenticate users; enforce roles on the backend | `aiops/auth/`, `aiops/api/security.py` |
| F10 | Show all of the above in a dashboard | `dashboard/` |

## 12. Non-functional requirements

| Area | Requirement | Status / evidence |
|---|---|---|
| Correctness | No label leakage; thresholds tuned on validation; test split used once | test `test_case_store_has_no_ground_truth`, `test_history_uses_train_cases_only` |
| Causality | Live mode sees only complete buckets | `test_window_exposes_only_complete_buckets`, live = batch test |
| Performance | Faster than real time on a laptop CPU | live p95 796 ms per 20 s window (≈25× real time) |
| Security | Every API route authenticated; writes need engineer role + CSRF token; hashed passwords; no file traversal | `tests/test_security.py` (47 tests) |
| Usability | Loading/error/empty states, keyboard access, mobile layout, WCAG AA contrast | browser checks in IMPLEMENTATION.md §C |
| Portability | Runs without a DB server (SQLite) or LLM key | defaults in `aiops/config.py` |

## 13. Technology stack and reasons

| Layer | Choice (version on the dev machine) | Why |
|---|---|---|
| Language | Python 3.12 | Data/ML ecosystem |
| Data | pandas 3, pyarrow (parquet), Drain3 0.9.11 | Columnar per-case store; Drain3 is the standard online log-template miner |
| ML | scikit-learn 1.6.1 (Isolation Forest, logistic regression, gradient boosting), PyTorch 2.14 CPU (LSTM autoencoder), NetworkX 3.7 | Small, explainable models that train on a laptop |
| Retrieval | sentence-transformers 6.1 (all-MiniLM-L6-v2), FAISS 1.15 | Fast local semantic search, no external service |
| Agent | LangGraph 1.2, Anthropic SDK (optional) | Explicit state machine with an interrupt for human approval |
| API | FastAPI 0.143, uvicorn 0.54, pydantic 2.14 | Typed validation, SSE streaming, OpenAPI docs |
| Database | SQLAlchemy 2.1; SQLite by default, MySQL 8 via `DATABASE_URL` | Zero-setup default, production DB supported |
| Auth | Standard library (`hashlib.scrypt`, `secrets`, `hmac`) | No extra native dependencies (the dev laptop blocks some compiled wheels) |
| Dashboard | React 19, TypeScript 5.8, Vite 6.4, react-router 7, Recharts, Cytoscape | Typed SPA; charts and graph rendering |
| Tests | pytest + FastAPI TestClient | Already used by the project |

## 14. System architecture

```
┌──────────── Data layer ────────────┐  ┌──────────────────── Analysis layer ────────────────────┐
│ RCAEval archives → dataset_pipeline │  │ detection → correlation → RCA → knowledge retrieval   │
│ → per-case store (artifacts/)       │→ │         ↑ shared service dependency graph (NetworkX)  │
│ → TelemetryFeed (batch | live)      │  └───────────────────────────┬────────────────────────────┘
└─────────────────────────────────────┘                              ↓
                       ┌──────────────── Decision layer ────────────────────────────────┐
                       │ LangGraph agent → FastAPI (+auth) → SQL DB → React dashboard   │
                       │                        ↑ engineer approves / rejects (dry run)  │
                       └─────────────────────────────────────────────────────────────────┘
```

## 15. Frontend architecture

- `src/main.tsx` → `BrowserRouter` → `AuthProvider` (`auth.tsx`) → `App` (`/login` public; everything else inside `RequireAuth` + `Shell`).
- `api.ts` is the only place that calls `fetch`: adds the CSRF header on POSTs, turns errors into readable `ApiError`s, and reports any 401 to `AuthProvider`, which returns the user to sign-in with a message.
- Pages: `Login`, `Incidents`, `IncidentDetail`, `Live` (`LiveHome`, `LiveSessionView`), `Evaluation`. Shared components: `Badges`, `States` (loading/error/empty/not-found/notice), `ServiceGraph`, `TimelineChart`.
- State is local to pages (React hooks); auth state is in context. No global store is needed.
- Styling: one CSS file with design tokens (light and dark), breakpoint at 720 px.

## 16. Backend architecture

- `aiops/api/main.py`: FastAPI app. Public routes (`/api/health`, `/api/auth/*`) and one protected router for everything else; serves the built dashboard.
- `aiops/api/security.py`: session dependency, role + CSRF checks, ID pattern, security headers, body-size limit, error handlers.
- `aiops/auth/`: password hashing, accounts, sessions, rate limiter, admin CLI.
- `aiops/service/pipeline.py`: orchestrates detection → correlation → RCA → agent for batch replay; persists results; applies decisions.
- `aiops/live/`: `TelemetryFeed` (replay; Prometheus stub), `LiveSession` (20 s ticks in a background thread), session manager (max 3 concurrent).
- ML modules: `detection/`, `correlation/`, `rca/`, `topology/`, `knowledge/`, `agent/`.

## 17. Database design

SQLAlchemy models in `aiops/db/models.py` (tables are created automatically on first start):

| Table | Purpose | Key columns |
|---|---|---|
| `incidents` | one correlated incident | id `INC-…`, case_id, application, start/end, estimated_onset, severity, status, affected_services |
| `anomaly_events` | de-duplicated alerts of an incident | incident_id → incidents, detector, signal_type, metric, score, severity, log_snippets |
| `rca_results` | RCA summary (1:1) | method, status, confidence, causal_path, predicted_fault_type |
| `rca_candidates` | ranked services | rank, service, score, confidence, reason_codes, features |
| `evidence` | evidence items E1…En | evidence_id, type, service, summary |
| `investigations` | agent output (1:1) | explanation, llm_used, grounding, retrieved, steps_taken |
| `recommendations` | proposed action | id `REC-…`, action_id, target, risk_level, approval_required, status |
| `approvals` | decisions | decision, reviewer (signed-in user), comment, decided_at |
| `audit_log` | every state change, decision, dry run, sign-in | ts, incident_id (nullable), actor, action, detail |
| `users` | accounts | email (unique, lower-case), display_name, password_hash (scrypt), role, is_active |
| `auth_sessions` | sign-in sessions | token_hash (SHA-256 of the cookie, PK), user_id → users, csrf_token, created/last_seen/expires, revoked_at |

## 18. Entity relationships

```
incidents 1─* anomaly_events
incidents 1─1 rca_results 1─* rca_candidates
                          1─* evidence
incidents 1─1 investigations
incidents 1─* recommendations 1─* approvals
incidents 1─* audit_log (by incident_id; sign-in rows have none)
users     1─* auth_sessions
```
All child rows cascade-delete with their parent.

## 19. Authentication and authorization

- **Sign-in:** `POST /api/auth/login` with e-mail and password (JSON). Passwords are hashed with scrypt (n=2¹⁴, r=8, p=1, 16-byte salt). Unknown account, disabled account and wrong password return the same message, and an unknown account still runs a dummy hash so timing does not reveal which e-mails exist.
- **Session:** a random 256-bit token in the `aiops_session` cookie (HttpOnly, SameSite=Strict, `Secure` when `AIOPS_COOKIE_SECURE=1`). Only its SHA-256 is stored. Sessions end on sign-out, after 12 h, or after 120 min idle (configurable). Password change or disabling an account revokes all sessions.
- **CSRF:** state-changing requests must send `X-CSRF-Token` equal to the token stored with the session (returned by login and `/api/auth/me`), in addition to the SameSite cookie.
- **Rate limiting:** after 5 failed attempts for an e-mail from one client address within 15 min (or 20 from one address), sign-in returns 429 with `Retry-After`, even for the right password.
- **Roles:** `viewer` can read everything; `engineer` can also replay cases, start/stop live sessions and approve/reject. Enforced on the backend; the UI hides or disables what the role cannot do.
- **Accounts:** created by an administrator with `python -m aiops.auth create-user`; no self-registration or e-mail password reset. *Forgot password?* on the sign-in page explains that an administrator resets it (`python -m aiops.auth set-password`).
- **Change password (P16):** any signed-in user (viewer or engineer) changes their own password under their name: `POST /api/auth/password` with the current password and the CSRF header. Wrong current passwords count towards the sign-in limit; other sessions of the account are signed out, the current one stays.
- **Audit:** sign-in, failed sign-in (user id only if the account exists; never the typed password or e-mail), sign-out, replays, live sessions (who started them), decisions.

## 20. API design

All responses are JSON; errors are `{"detail": "..."}`. Interactive docs: `http://127.0.0.1:8000/docs`.

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/health` | public | status, DB kind, LLM mode, model warm-up, case count |
| POST | `/api/auth/login` | public | sign in (sets cookie, returns user + CSRF token) |
| GET | `/api/auth/me` | signed in | current user + CSRF token (401 otherwise) |
| POST | `/api/auth/logout` | public (idempotent) | end session, clear cookie |
| POST | `/api/auth/password` | signed in (any role) + CSRF | change own password `{"current_password", "new_password"}`; other sessions signed out |
| GET | `/api/cases?split=&source=&application=&limit=` | signed in | list cases |
| POST | `/api/cases/{case_id}/replay` | engineer + CSRF | batch replay → incident ids |
| GET | `/api/cases/{case_id}/ground_truth` | signed in | evaluation aid only |
| GET | `/api/incidents?case_id=&limit=` | signed in | incident summaries |
| GET | `/api/incidents/{id}` | signed in | full incident incl. RCA, investigation, recommendations, audit |
| GET | `/api/incidents/{id}/timeline` | signed in | metric series for the chart |
| GET | `/api/incidents/{id}/graph` | signed in | dependency graph with ranks/path |
| POST | `/api/recommendations/{id}/decision` | engineer + CSRF | `{"decision": "approve"\|"reject", "comment": "..."}` |
| POST | `/api/live/sessions` | engineer + CSRF | start a live replay |
| GET | `/api/live/sessions`, `/{id}`, `/{id}/events`, `/{id}/timeline` | signed in | session list, state, events, live chart data |
| GET | `/api/live/sessions/{id}/stream` | signed in | Server-Sent Events |
| POST | `/api/live/sessions/{id}/stop` | engineer + CSRF | stop |
| GET | `/api/eval/summary` | signed in | test-split results |

Status codes: 401 not signed in / expired; 403 wrong role or missing CSRF token; 404 unknown id; 409 decision already made; 413 body > 64 kB; 422 invalid input; 429 too many sign-in failures or live sessions.

## 21. Data flow

1. `dataset_pipeline/` reads the zip archives, normalises schemas and timestamps, harmonises metric names, masks and redacts logs, mines Drain3 templates, derives caller→callee edges from spans, and splits cases 440/146/150 (stratified, case level).
2. `aiops.data.build_case_store` writes one folder per case (`meta.json` without labels, 10 s metrics, 1-min features, log-template counts, trace edges).
3. A `TelemetryFeed` exposes a case all at once (batch) or window by window (live).
4. Detectors produce `AnomalyEvent`s → correlation produces `Incident`s → RCA produces candidates, path, evidence, fault type → retrieval adds documents → the agent writes the explanation and a recommendation → all persisted in the DB → the dashboard reads them through the API.

## 22. Important workflows

**Engineer triages a live incident:** sign in → Live monitoring → choose case, speed, delay → Start → watch anomalies stream in → incident card appears → after the diagnosis delay, "Open investigation" → read ranking, evidence, graph, explanation → add a comment → Approve (dry run recorded) or Reject.

**Viewer reviews history:** sign in → Incidents → open an incident → read audit trail (who approved, when, comment).

**Evaluator checks a result:** open an incident → "Reveal injected fault" → compare with the top candidate; Evaluation page for aggregate numbers.

**Administrator onboards a user:** `python -m aiops.auth create-user --email … --role engineer|viewer` → share the password through a secure channel → the user signs in.

## 23. Third-party integrations

| Integration | Use | Required? |
|---|---|---|
| RCAEval benchmark data (Pham et al., WWW 2025 companion) | all experiments | yes (zip archives) |
| Hugging Face model `sentence-transformers/all-MiniLM-L6-v2` | embeddings | downloaded once, then cached |
| Anthropic API (Claude) | LLM explanations | optional; template explainer without a key |
| MySQL 8 | production database | optional; SQLite default |
| Prometheus / Loki / Jaeger | real-cluster telemetry | **Planned** (`PrometheusFeed` stub) |

## 24. Security design

- Authentication and authorization as in §19; a test enumerates every documented API route and asserts 401 when signed out.
- **Path traversal fixed (P12):** the dashboard file server previously returned any readable file for URLs such as `/..%2f..%2fREADME.md`; paths are now resolved and must stay inside `dashboard/dist`.
- Input validation: pydantic length limits, bounded query parameters, an ID pattern (letters, digits, `_`, `-`) for every path id, 64 kB request-body limit; validation errors never echo submitted values.
- Response headers: Content-Security-Policy (`script-src 'self'`, `frame-ancestors 'none'`, …), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on API responses.
- SQL: ORM with bound parameters only. XSS: React escapes text; no `dangerouslySetInnerHTML`; CSP as a second layer.
- Agent safety: action allowlist with fixed risk levels, no automatic action on datastores, runbook consistency check, grounding check on explanations, human approval, dry-run execution.
- Secrets: only environment variables; `.env*` and local credential files are git-ignored; no secret is logged.

## 25. Error-handling strategy

- Backend: expected problems raise `HTTPException` with a clear message; validation errors return 422 with field locations; unexpected exceptions are logged server-side with a stack trace and return a generic JSON 500.
- Frontend: every page shows a loading state, an error card with "Try again", and an empty state; unknown ids show a not-found card; a 401 anywhere returns to sign-in with the reason; if the server cannot be reached at start-up the user sees "Cannot reach the server" with a retry instead of a misleading sign-in page.
- Pipeline: an ungrounded LLM answer is replaced by the template; an action that fails the safety gate is replaced by a read-only one; a failed live session is marked `failed` with its error.

## 26. Performance considerations

- Batch replay of one case: about 5–30 s on the dev laptop (detection + RCA + agent; model loading dominates the first run).
- Live mode: p50 209 ms / p95 796 ms per 20 s window with 3 parallel sessions.
- Models are loaded once in the background at API start (~45 s on the dev laptop); `/api/health` reports progress.
- Case loading is cached (`lru_cache`, 32 cases). Session checks write `last_seen_at` at most once a minute.
- scrypt costs ~50 ms per sign-in by design (slows guessing).

## 27. Testing strategy

| Layer | What | Command |
|---|---|---|
| Unit | detectors, RCA helpers, correlation, grounding, safety, passwords, rate limiter | `pytest tests -q` |
| Integration | API end to end on real cases; live sessions; live = batch equivalence | same |
| Security | auth, sessions, CSRF, roles, traversal, headers, limits, injection strings | `pytest tests/test_security.py -q` |
| Data | dataset validation (16 checks), pipeline tests (27) | see `dataset_pipeline/README.md` |
| Frontend | type-check, lint, production build; manual browser E2E (recorded) | `npm --prefix dashboard run lint`, `run build` |

## 28. Installation requirements

Windows 10/11 (development and verification machine); Python 3.11+ (3.12 used), Node.js 20+ (24 used), ~6 GB disk for data and models, internet once for Python/npm packages and the embedding model. The RCAEval zip archives are required to rebuild data. Full steps: [MANUAL_RUN_GUIDE.md](MANUAL_RUN_GUIDE.md).

## 29. Deployment architecture

- **Implemented:** one process (`uvicorn aiops.api.main:app`) serves the API and the built dashboard; SQLite file in `artifacts/`. Development mode adds the Vite dev server on :5173, which proxies `/api` to :8000.
- **Provided but untested on the dev machine:** `docker-compose.yml` with MySQL 8 + the API (Docker is not installed there).
- **For a real deployment (Planned):** HTTPS reverse proxy, `AIOPS_COOKIE_SECURE=1`, MySQL, a single API worker (live sessions and the sign-in limiter are in-process), backups of the DB.

## 30. Current implementation status

All phases P0–P11 (pipeline, detectors, RCA, retrieval, agent, API, dashboard, live mode, housekeeping) are complete and verified (see [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)). P12 (authentication, security hardening, UI/UX pass, tests, documentation) status is tracked at the top of [IMPLEMENTATION.md](IMPLEMENTATION.md).

## 30b. Projects and dataset-variant isolation (P13, P14)

The **original project** (AI Incident Response Engineer) is the complete system over all 736 cases; its incidents keep `project_id = NULL`; Live monitoring and Evaluation are unchanged, and since P15 the Incidents page is the global list across projects. **Nine dataset-variant projects** (one per RCAEval variant, created by `python -m aiops.projects setup`) each hold only their own variant: per-variant files cut from the combined dataset (`combined_metrics.csv`, `combined_logs.csv`, `combined_traces.csv` where the modality exists, `labels.csv` kept separate as evaluation-only ground truth), a link to the untouched source archive with its SHA-256 and integrity result, and a validation report. In a variant project, *Data processing* (called *Analysis* in P14) lists only that variant's cases; running one creates incidents tagged with the project id; retrieval of past incidents is restricted to the same variant; the dependency view shows the documented topology plus edges observed in that variant's traces. Every incident and project endpoint checks project membership (others get "not found"). Shared on purpose: the trained detection/RCA models and the general runbooks (see Known limitations). Inventory: [docs/ALL_DATASET_PROJECT_INVENTORY.md](docs/ALL_DATASET_PROJECT_INVENTORY.md).

## 30c. Project-wise incident management (P15)

Every incident belongs to a project (original or dataset variant). The project workspace has grouped sections: Overview; Data (Datasets, Files, Data processing); Analysis (Anomaly detection, Incidents, Root cause analysis, Dependency graph, AI investigation); Project (Reports, Technology, Progress, Documentation, Settings). General projects have no analysis sections. The Incidents page is a global list with project, family, variant, severity, status, service and date filters. An incident page has nine sections: overview, observed vs inferred problem description, anomaly evidence, two-clock timeline, RCA (inconclusive when the evidence is weak; scores labelled relative), dependency graph, AI investigation (project-scoped retrieval, re-run with history), recommended resolution (human approval, dry run) and activity. A lifecycle (Detected → Open → Investigating → Root cause identified → Awaiting approval → Remediating → Resolved, plus False positive, Reopened and Closed) accepts only valid transitions. Every change is audit-logged, and only a person with a note can resolve an incident. Details: [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) and the other Phase 15 documents in `docs/`.

## 31. Known limitations

- All telemetry is replayed from recordings; no live cluster is connected.
- No LLM key on the dev machine: every reported result uses the template explainer; LLM explanations are not evaluated.
- RE3 fault types are undocumented, so RE3 is scored on root-cause service only; RE3 has only 21 test cases.
- Train Ticket traces cover 27 of 68 components; Sock Shop has no traces.
- RCA confidences are softmax scores, not calibrated probabilities.
- Secondary incidents that open long after the fault are diagnosed less reliably (their "before" window already contains the fault).
- Live sessions and the sign-in limiter live in process memory (lost on restart; not shared across workers).
- No self-service password reset, no multi-factor authentication, no account management UI.
- No automated frontend tests (manual browser E2E is recorded instead).

- Dataset-variant projects share the detection/RCA models trained once on the train split of all variants (no per-variant retraining; RE3 variants have ~18 training cases each).

## 32. Future improvements

1. Implement `PrometheusFeed` and run on a real Online Boutique cluster with chaos experiments.
2. Evaluate LLM explanations (grounding, usefulness) with an API key.
3. A sequence model over log templates (DeepLog-style) to make logs a useful trigger.
4. Calibrate RCA confidence (e.g. temperature scaling on validation).
5. Account management UI for administrators, optional SSO/OIDC and MFA.
6. Playwright E2E tests for the dashboard.
7. Shared store (Redis) for sessions/limits to allow several API workers.

## 33. Unique selling points

- **Evidence-cited RCA**: every ranking comes with reason codes, a propagation path and numbered evidence that the explanation must cite.
- **Measured end to end and live**, not only with the fault time given; live = batch is proven by a test.
- **Safe by construction**: allowlisted actions, grounding check, human approval, dry run, full audit trail, authenticated and role-checked.
- **Leak-free evaluation** on a public benchmark: case-level split, thresholds tuned on validation, test used once, tests that guard against label leakage.
- **Runs on a laptop** without GPU, DB server or API key.

## 34. Demonstration workflow (about 5 minutes)

1. Start the API (MANUAL_RUN_GUIDE §8) and open `http://127.0.0.1:8000` → sign-in page; show a wrong password message, then sign in as an engineer.
2. **Live monitoring** → case `RE2-OB__checkoutservice_cpu__2`, 60×, diagnose 60 s after detection → Start. Narrate: warm-up baseline, anomalies streaming in, incident card, diagnosis.
3. **Open investigation** → timeline, ranking (checkoutservice first), propagation path, evidence, graph, AI investigation, retrieved runbook.
4. Approve with a comment → success notice; show the audit trail entry with your e-mail and the dry-run record.
5. "Reveal injected fault" → correct.
6. **Evaluation** page → 91.3% / 82.7% / 84.7% and the baselines.
7. Optional: sign out, sign in as a viewer → approve controls are replaced by a read-only note.

## 35. Frequently asked questions

- **Is this running on a real cluster?** No. It replays recorded telemetry from a public benchmark, exactly as a live feed would deliver it. A Prometheus feed is designed but not implemented.
- **Does the AI take actions?** No. It proposes one action from a fixed list; an engineer must approve, and approval only records a dry run.
- **Does it need ChatGPT/Claude?** No. Without an API key a deterministic template writes the explanation; the root cause is always decided by the RCA algorithms.
- **Why not deep learning for RCA?** The evidence-weighted model has 9 interpretable weights, trains on 440 cases, and beats the baselines when the fault time is given; it is also explainable.
- **How do I add a user?** `python -m aiops.auth create-user --email … --role engineer`.

## 36. Interview explanation

"I built an incident-response assistant for microservices. It replays real fault-injection experiments from the RCAEval benchmark through a pipeline I designed: robust z-score and Isolation Forest detectors open incidents, union-find correlation over time and the service dependency graph collapses about 19 alerts into 2 incidents, and an evidence-weighted ranker, a logistic regression over nine signals including a personalised PageRank score, finds the root cause first in 91% of held-out cases with the fault time given, beating N-sigma and BARO-style baselines. A LangGraph agent retrieves the right runbook and proposes one allowlisted action that an engineer must approve. I validated that the streaming mode never looks ahead by proving the live alerts equal the batch alerts, and I secured the FastAPI backend with hashed passwords, server-side sessions, CSRF tokens, role checks and a fix for a path-traversal bug I found during an audit."

## 37. Concise project pitch

On-call engineers lose the first, most expensive minutes of an outage working out which service failed. Our system turns an alert storm into a short ranked list of likely causes with the evidence behind each, the right runbook and a safe next step. It found the true cause first in 91% of 150 unseen benchmark faults, and it never acts without a human.

## 38. 60-second presentation script

> "When one service in a microservice system fails, dozens of alerts fire everywhere, and the loudest service is usually just a victim. Our project, the AI Incident Response Engineer, automates the first fifteen minutes of triage.
> It reads metrics, logs and traces, detects anomalies with statistical and machine-learning detectors, and groups related alerts into one incident, about ten times fewer things to look at.
> Then it ranks the likely root-cause services using evidence and the service dependency graph, and shows why: which signal moved first, which callers were affected, which log lines appeared.
> An agent retrieves the matching runbook and past incidents and proposes one safe action from an approved list, and only a signed-in engineer can approve it.
> On 150 unseen faults from the public RCAEval benchmark, the true cause was ranked first 91% of the time, ahead of standard baselines, and in live streaming mode the diagnosis arrives about three minutes after the fault.
> Let me show you a live incident."

## 39. Detailed technical explanation

**Detection.** Each service's 4-minute warm-up is its reference. The robust z-score uses median and MAD with a floor; an alert needs |z| ≥ 20 in 9 of the last 12 points (tuned on validation). Isolation Forest (200 trees, 512 samples) scores per-service vectors of metric z-scores and an LSTM autoencoder (sequence 12, hidden 32) scores reconstruction error; both are trained per application on normal (pre-fault) train data; logs use new-template detection and a Poisson test on template counts (α = 1e-10); traces use robust z-scores of edge latency/error. Scores map to 1 − 2^(−r) where r is the score relative to the threshold. Only z-score and Isolation Forest may open incidents (best balanced accuracy on validation); the others add evidence.
**Correlation.** Fingerprint de-duplication, then union-find joins events ≤ 5 min apart whose services are ≤ 2 hops apart in the dependency graph (observed trace edges merged with documented topology).
**RCA.** For each candidate service the system computes the shift between before/after windows around the estimated onset, onset earliness, downstream coverage, consistency, cross-signal agreement, a victim penalty and a personalised PageRank score (teleport α = 0.15 to anomalous services). A logistic regression trained on the train split weights them; softmax gives confidences; gradient-boosted trees predict the fault type. The evidence bundle cites the strongest observations.
**Retrieval and agent.** MiniLM embeddings in a FAISS inner-product index over runbooks, app notes and train-split incident write-ups, filtered by application and diversified with MMR. The LangGraph graph validates → summarises → retrieves → reasons → plans → checks safety → interrupts for approval → records. The grounding check rejects explanations that name a service not present in the RCA result, evidence or retrieved documents, cite an evidence id that does not exist, or mention a metric absent from the evidence.
**Live mode.** `ReplayFeed` advances a simulated clock; each 20 s tick exposes only complete 10 s metric buckets and complete 1-minute log/trace buckets; detection runs incrementally; incidents keep stable ids; RCA runs after the configured delay.
**Security.** See §19 and §24.

## 40. Potential evaluator questions and suggested answers

| Question | Suggested answer |
|---|---|
| How do you know there is no data leakage? | Labels are read only by `labels.py`, imported only by evaluation/training code; the case store has no label columns (tested); split is case-level; thresholds tuned on validation; past incidents in the knowledge base come from train cases only (tested). |
| Why is end-to-end accuracy lower than 91%? | The anomaly time is estimated instead of given (median offset +14 s), and some cases produce several incidents; end-to-end AC@1 is 82.7%, still above N-sigma (70.7%) and BARO-style (74.0%); PageRank is equal (83.3%). |
| What happens if the LLM hallucinates? | The grounding check rejects any explanation naming services, evidence ids or metrics that are not in the RCA result, evidence or retrieved documents; the template is used instead. The LLM never chooses the root cause, and actions are limited to an allowlist. |
| Is the live mode really live? | It is a faithful stream of recorded data: a test proves the alerts raised tick by tick equal the offline alerts, so no future data is used. Connecting real Prometheus data needs one class (`PrometheusFeed.snapshot`). |
| How is the system secured? | Server-side sessions with hashed tokens in HttpOnly SameSite=Strict cookies, scrypt passwords, CSRF header, rate-limited sign-in, roles enforced on the backend, input limits, CSP and other headers; 47 security tests. An audit found and fixed a path-traversal file read. |
| What are the weaknesses? | Replay only; RE3 is small; logs are weak as a trigger; confidences are not calibrated; no LLM evaluation; in-process session state for live mode. |
| Why SQLite? | Zero setup for evaluation; MySQL works by changing `DATABASE_URL` (compose file provided). |
| How long does diagnosis take? | Live: incident a median 112 s after the fault, diagnosis 60 s later; processing is about 25× faster than real time. |
