# AI Incident Response Engineer

An agentic AIOps system for anomaly detection, incident correlation and root cause analysis in microservices, with retrieval-augmented, human-approved remediation advice.

It replays real fault-injection experiments from the public **RCAEval** benchmark (736 cases across Online Boutique, Sock Shop and Train Ticket). Each case flows through the full incident-response loop exactly as if it were live:

```
metrics + logs + traces ─▶ anomaly detection ─▶ incident correlation ─▶ root cause analysis
      ─▶ knowledge retrieval (runbooks + past incidents) ─▶ investigation agent ─▶ engineer approves / rejects
```

| Document | Contents |
|---|---|
| [PROJECT.md](PROJECT.md) | Full description: architecture, design, security, demo script, pitch, evaluator Q&A |
| [MANUAL_RUN_GUIDE.md](MANUAL_RUN_GUIDE.md) | Clean-machine setup, running, testing, troubleshooting |
| [IMPLEMENTATION.md](IMPLEMENTATION.md) | Live task tracker, test log, audit and risk register (P12 onwards) |
| [COMPARE.md](COMPARE.md) | Comparison with alternatives, with evidence |
| [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) | Test-set results |
| [docs/ALL_DATASET_PROJECT_INVENTORY.md](docs/ALL_DATASET_PROJECT_INVENTORY.md) | All dataset variants, archives, duplicates and their projects |
| [ALGORITHMS.md](ALGORITHMS.md) | Every algorithm and where it lives |
| [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) | History of phases P0–P11 (frozen) |

## What each stage does

| Stage | Algorithms | Code |
|---|---|---|
| Data | RCAEval archives → unified per-case store; Drain3 log templates; card-number redaction | `dataset_pipeline/`, `aiops/data/` |
| Detection | Robust z-score (median/MAD), Isolation Forest, LSTM autoencoder (PyTorch), Poisson log-template test, trace-edge latency/error shifts; all tuned on the validation split | `aiops/detection/` |
| Correlation | Fingerprint dedup + union-find over time and dependency-graph distance | `aiops/correlation/` |
| Root cause analysis | N-sigma and BARO-style baselines, personalised PageRank walk, and an evidence-weighted ranker whose weights are learned by logistic regression; causal path and cited evidence bundle; gradient-boosted fault-type classifier | `aiops/rca/`, `aiops/topology/` |
| Knowledge (RAG) | 10 runbooks, 3 application notes, 440 past-incident write-ups (train split only); sentence-transformer embeddings in FAISS | `aiops/knowledge/` |
| Agent | LangGraph: validate → summarise → retrieve → reason → plan → safety gate → **human approval** → record (dry run) | `aiops/agent/` |
| Backend | FastAPI + SQLAlchemy (MySQL or SQLite), full audit log | `aiops/api/`, `aiops/db/`, `aiops/service/` |
| Accounts & security | scrypt password hashes, server-side sessions (HttpOnly cookie), CSRF token, roles (`engineer`, `viewer`), sign-in rate limit, security headers | `aiops/auth/`, `aiops/api/security.py` |
| Dashboard | React + TypeScript (Vite): sign-in, incidents, timeline, service graph, RCA ranking, evidence, AI investigation, approval, live monitoring, evaluation | `dashboard/` |

## Quick start (Windows, Git Bash or PowerShell)

Prerequisites: Python 3.11+ and Node 20+. The RCAEval zip archives must be at the paths listed in `dataset_pipeline/src/common.py`.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```

On the development machine, open `.venv/pyvenv.cfg` and make sure it says `include-system-site-packages = true`; the venv uses the system's pyarrow (see *Machine-specific notes*). Re-running `python -m venv .venv` resets this line to `false`, and then nothing can load case data (HTTP 500, "Unable to find a usable engine … pyarrow").

Rebuild everything: data, case store, models, knowledge base, evaluation and results report.

```bash
.venv/Scripts/python -m aiops.build_all
```

Any single stage can be run instead (`data`, `store`, `detect`, `rca`, `kb`, `eval`, `report`):

```bash
.venv/Scripts/python -m aiops.build_all eval report
```

Create your first account (there is no sign-up page; the CLI asks for the password twice):

```bash
.venv/Scripts/python -m aiops.auth create-user --email you@example.com --role engineer
```

Run the API. It also serves the built dashboard at http://127.0.0.1:8000, where you sign in.

```bash
.venv/Scripts/python -m uvicorn aiops.api.main:app --port 8000
```

Build the dashboard once (or run `npm run dev` inside `dashboard/` for hot reload on port 5173):

```bash
npm --prefix dashboard install
```

```bash
npm --prefix dashboard run build
```

Run the tests:

```bash
.venv/Scripts/python -m pytest tests -q
```

## Live mode

Sign in as an `engineer`, open **Live monitoring**, pick a case, a speed (real time, 10×, 30× or 60×) and a diagnosis delay (default 60 s after detection: the live evaluation showed no accuracy gain from waiting longer), then press *Start live session*.

- **Streaming.** The recording is streamed as if it were happening now. Every 20 simulated seconds the newly arrived telemetry is analysed, and only data that would already exist at that moment is visible: complete 10 s metric buckets and complete 1-minute log/trace buckets.
- **What you see.** Anomalies arrive in a live event stream. An incident card appears the moment the trigger detectors fire, and a countdown shows when the diagnosis will run. Once root cause analysis and the agent finish, *Open investigation* leads to the full incident page, where the engineer approves or rejects as usual.
- **Model loading.** Models are loaded once in the background when the API starts (about 45 s on the development laptop; `/api/health` → `models.status`).
- **API** (all routes need a signed-in user; POSTs need the `engineer` role and the `X-CSRF-Token` header; see PROJECT.md §20). `POST /api/live/sessions`, `GET /api/live/sessions/{id}`, `GET /api/live/sessions/{id}/stream` (Server-Sent Events), `GET /api/live/sessions/{id}/timeline`, `POST /api/live/sessions/{id}/stop`.
- **Connecting a real cluster.** `aiops/live/feed.py` defines the `TelemetryFeed` interface. `ReplayFeed` plays recorded cases; `PrometheusFeed` is a documented hook listing the Prometheus, Loki and Jaeger queries that map onto the eight canonical metrics, log templates and trace edges. Implementing its `snapshot()` is the only change needed; detection, RCA, agent, API and dashboard stay the same.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///artifacts/aiops.db` | e.g. `mysql+pymysql://user:pass@localhost:3306/aiops` for MySQL |
| `ANTHROPIC_API_KEY` | unset | Enables Claude-written explanations. Without credentials the deterministic template explainer is used |
| `AIOPS_LLM_MODEL` | `claude-opus-5-5` | Model used by the agent |
| `AIOPS_LLM_DISABLED` | unset | `1` forces template mode |
| `AIOPS_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Embedding model for the knowledge index |
| `AIOPS_SESSION_HOURS` / `AIOPS_SESSION_IDLE_MINUTES` | `12` / `120` | Sign-in lifetime / idle timeout |
| `AIOPS_COOKIE_SECURE` | unset | `1` behind HTTPS (cookie sent over HTTPS only) |
| `AIOPS_LOGIN_MAX_FAILURES` / `AIOPS_LOGIN_WINDOW_MINUTES` | `5` / `15` | Sign-in lock-out |
| `AIOPS_RAW_DIR` | unset | Folder holding all 9 RCAEval zip files (default: `LS/` and the repo root) |

Full list and examples: [MANUAL_RUN_GUIDE.md §5](MANUAL_RUN_GUIDE.md).

## Guarantees built into the design

- **No label leakage.** Ground truth is read only by `aiops/data/labels.py`, which only evaluation and train-split training code import. Thresholds are tuned on validation; test is used once. Past-incident write-ups come from train cases only (a test checks this).
- **The LLM never decides the root cause.** It explains the deterministic RCA, must cite evidence ids, and is grounding-checked; an ungrounded answer is replaced by the template.
- **Nothing is executed.** Actions come from a fixed allowlist with fixed risk levels. Everything above low risk needs approval, and an approved action is recorded as a dry run in the audit log.
- **Only signed-in users, only allowed actions.** Every API route except health and sign-in requires a session; changing anything requires the `engineer` role and a CSRF token; the approver recorded in the audit trail is the signed-in user (it cannot be typed in).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Starting a live session or opening an incident gives **500 Internal Server Error**; `/api/health` shows `"pyarrow": false` | `.venv/pyvenv.cfg` was reset to `include-system-site-packages = false` (e.g. by re-running `python -m venv .venv`) | Set it back to `true`, then restart the server |
| Sidebar stays on **Models: warming** | First start loads PyTorch and the embedding model | Wait 30 s – 2 min |
| "Address already in use" on port 8000 | A server is already running | Use that one, or stop it first |
| Page looks outdated after an update | Browser cache | Ctrl+Shift+R |
| Cannot sign in | No account in this database (`DATABASE_URL` selects it) | `python -m aiops.auth list`, then `create-user` |
| "Too many failed sign-in attempts" | 5 failures in 15 min | Wait, or restart the API |
| Forgotten password | | `python -m aiops.auth set-password --email …` |

More cases: [MANUAL_RUN_GUIDE.md §13](MANUAL_RUN_GUIDE.md).

## Machine-specific notes

Windows Application Control on the development machine blocks a few compiled libraries in a fresh virtual environment. The workarounds are documented in `requirements.txt` and `.venv/pyvenv.cfg`:

- scikit-learn is pinned to 1.6.0; pandas 2.3.3, torch 2.14.0+cpu and regex 2025.11.3 are used because newer copies are blocked (Nov 2026).
- SQLAlchemy is installed as a pure-Python build: `DISABLE_SQLALCHEMY_CEXT=1 pip install --no-binary sqlalchemy sqlalchemy`.
- The venv reuses the system's pyarrow (`include-system-site-packages = true`).
