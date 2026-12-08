# Manual Run Guide

How to install, run, test and troubleshoot the AI Incident Response Engineer on a clean machine. Every command below was run on the development machine (Windows 11, Python 3.12.10, Node 24.18, npm 11.16) on 2026-11-02 unless marked **(not re-run)**.

Commands are shown for **Git Bash** (or any POSIX shell). PowerShell equivalents are given where they differ. Run everything from the repository root (the folder that contains `aiops/`, `dashboard/` and `requirements.txt`).

---

## 1. Supported systems and prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Operating system | Windows 10/11 (verified); Linux/macOS should work (paths in the code are relative) but were not tested | |
| Python | 3.11 or newer (3.12.10 verified) | `py --version` / `python --version` |
| Node.js + npm | Node 20+ (24.18 verified), npm 10+ | only for building or developing the dashboard |
| Disk | ~6 GB free | data, case store, models |
| Network | once, for pip/npm packages and the embedding model (`all-MiniLM-L6-v2`, ~90 MB from Hugging Face) | |
| Database | none required (SQLite file is created automatically); MySQL 8 optional | |
| Docker | optional, only for `docker-compose.yml` **(not tested: Docker is not installed on the dev machine)** | |
| RCAEval archives | the 9 zip files (RE1/RE2/RE3 × OB/SS/TT) | only needed to rebuild the data (§6) |

## 2. Repository layout (what matters for running)

```
aiops/                 Python package: data, detection, correlation, rca, knowledge, agent, live, auth, api, db
dashboard/             React + TypeScript dashboard (Vite)
dataset_pipeline/      raw-archive → processed-data pipeline and its tests
artifacts/             generated: case_store/, models/, kb_index/, eval/, aiops.db (SQLite)
tests/                 system tests (pytest)
requirements.txt       Python dependencies
docker-compose.yml     optional MySQL + API
.claude/launch.json    run configurations used by the Claude desktop app
```

Archive locations expected by `dataset_pipeline/src/common.py`: `LS/RE1-*.zip`, `LS/RE3-*.zip`, and `RE2-*.zip` in the repository root. To keep all nine in one folder instead, set `AIOPS_RAW_DIR` to that folder.

## 3. Install the Python environment

**(not re-run on 2026-11-02: re-creating the venv would reset the working one on the dev laptop; last run 2026-10-09)**

```bash
python -m venv .venv
```

```bash
.venv/Scripts/python -m pip install -r requirements.txt
```

On Linux/macOS use `.venv/bin/python` instead of `.venv/Scripts/python` throughout.

**Development-laptop specific (Windows Application Control):** some compiled wheels are blocked in a fresh venv. The working setup is: scikit-learn pinned to 1.6.0 (already in `requirements.txt`; since Nov 2026 also pandas 2.3.3, torch 2.14.0+cpu, regex 2025.11.3), SQLAlchemy built without its C extension, and the system Python's pyarrow:

```bash
DISABLE_SQLALCHEMY_CEXT=1 .venv/Scripts/python -m pip install --no-binary sqlalchemy --force-reinstall sqlalchemy
```

Then open `.venv/pyvenv.cfg` and set `include-system-site-packages = true`. On a machine without Application Control none of this is needed. Check the result (verified):

```bash
.venv/Scripts/python -c "import pyarrow, sklearn, torch, fastapi, sqlalchemy; print('imports ok')"
```

## 4. Install the dashboard

```bash
npm --prefix dashboard install
```

```bash
npm --prefix dashboard run build
```

The build writes `dashboard/dist/`, which the API serves at `/`.

npm 11 may print `npm warn allow-scripts esbuild@… (install scripts present)`. This was observed on the dev machine and the build still succeeds, because esbuild ships its binary as a platform package. If a build ever fails with an esbuild error, run `npm approve-scripts esbuild` inside `dashboard/` and install again.

## 5. Configuration (environment variables)

The application reads **environment variables only** (it does not load `.env` files). All have safe defaults for local use; defaults are defined in `aiops/config.py`.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///<repo>/artifacts/aiops.db` | e.g. `mysql+pymysql://USER:PASSWORD@localhost:3306/aiops` |
| `AIOPS_ARTIFACTS` | `<repo>/artifacts` | where case store, models, index, eval and the SQLite DB live |
| `AIOPS_RAW_DIR` | unset | one folder that holds all 9 RCAEval zip files |
| `ANTHROPIC_API_KEY` | unset | enables LLM-written explanations; template explainer otherwise |
| `AIOPS_LLM_MODEL` | `claude-opus-5-5` | model used when a key is set |
| `AIOPS_LLM_DISABLED` | unset | `1` forces template mode |
| `AIOPS_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | retrieval embeddings |
| `AIOPS_SESSION_HOURS` | `12` | absolute sign-in lifetime |
| `AIOPS_SESSION_IDLE_MINUTES` | `120` | sign-out after inactivity |
| `AIOPS_COOKIE_SECURE` | unset (off) | set to `1` whenever the site is served over HTTPS |
| `AIOPS_LOGIN_MAX_FAILURES` | `5` | failed sign-ins per e-mail + client before lock-out |
| `AIOPS_LOGIN_WINDOW_MINUTES` | `15` | lock-out window |
| `AIOPS_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | only needed if another origin calls the API directly |
| `AIOPS_UPLOAD_MAX_MB` | `512` | largest single file accepted by the Projects section |

Example with placeholders (Git Bash):

```bash
export DATABASE_URL="mysql+pymysql://aiops_user:CHANGE_ME@localhost:3306/aiops"
export ANTHROPIC_API_KEY="YOUR_KEY_HERE"
export AIOPS_COOKIE_SECURE=1
```

PowerShell: `$env:DATABASE_URL = "mysql+pymysql://aiops_user:CHANGE_ME@localhost:3306/aiops"`. Never commit real values; `.env*` files are git-ignored in case you keep them for your own shell scripts.

An integer variable with a non-integer value stops the API at start-up with a message naming the variable.

## 6. Data, models and the database

**If `artifacts/case_store/` already contains 736 case folders** (it does on the development machine), skip to §7: models (`artifacts/models`), the knowledge index (`artifacts/kb_index`) and evaluation results (`artifacts/eval`) are tracked in the repository.

Check:

```bash
.venv/Scripts/python -c "from aiops import config; print(len(list(config.CASE_STORE.glob('*/meta.json'))), 'cases in store')"
```

To rebuild everything from the zip archives **(not re-run on 2026-11-02; last full run 2026-10-09, about 1.5–2 hours on the dev laptop)**:

```bash
.venv/Scripts/python -m aiops.build_all
```

Single stages: `data`, `store`, `detect`, `rca`, `kb`, `eval`, `report`, e.g.

```bash
.venv/Scripts/python -m aiops.build_all eval report
```

**Database:** nothing to do. On first start the API creates all tables (incidents, recommendations, audit log, users, sessions, …) in SQLite, or in the MySQL database named in `DATABASE_URL` (create the empty database and user first). Schema changes are additive (`create_all` creates missing tables and leaves existing ones alone); there is no migration tool.

## 7. Create an account

There is no sign-up page. Create the first account with the CLI (it asks for the password twice, hidden; minimum 10 characters):

```bash
.venv/Scripts/python -m aiops.auth create-user --email you@example.com --role engineer --name "Your Name"
```

Other account commands:

```bash
.venv/Scripts/python -m aiops.auth list
```

```bash
.venv/Scripts/python -m aiops.auth create-user --email reviewer@example.com --role viewer --generate-password
```

`--generate-password` prints a random password once. `set-password`, `set-role`, `disable` and `enable` take `--email`; changing a password or disabling an account signs that account out everywhere. Roles: `engineer` (replay, live sessions, approve/reject) and `viewer` (read only).

Signed-in users can change their own password in the dashboard (*Change password* under their name). A forgotten password is reset by an administrator with `set-password` above; *Forgot password?* on the sign-in page shows that command. There is no e-mail reset.

Accounts are stored in the database selected by `DATABASE_URL`, so tests and the dev server never share accounts. **Use test accounts for demos**, never a password you use elsewhere.

## 7b. Projects: original project and one project per dataset variant

The Projects section holds user projects and, after this one-off command, the original AI Incident Response project plus one project per RCAEval dataset variant (RE1-OB … RE3-TT), built from the real files. It is idempotent: running it again never creates a second project for a variant or a duplicate file (about 5 minutes: it hashes and CRC-checks ~5 GB of archives and splits ~1 GB of combined data).

```bash
.venv/Scripts/python -m aiops.projects setup --owner you@example.com --member colleague@example.com:viewer
```

Optional, read-only inventory of archives, duplicates and variants:

```bash
.venv/Scripts/python -m aiops.projects inventory
```

Run the pipeline on N test cases inside every variant project (incidents stay in that project):

```bash
.venv/Scripts/python -m aiops.projects analyse --owner you@example.com --per-variant 3
```

Result: `docs/ALL_DATASET_PROJECT_INVENTORY.md`; per-variant files in `artifacts/projects/<project id>/` (not in git).

Incidents (P15): each project's incidents are under *Analysis → Incidents* in its workspace; the *Incidents* menu lists all projects you can see. See [docs/USER_MANUAL.md](docs/USER_MANUAL.md). Databases with incidents written before P15 may hold "Awaiting approval" rows with no pending approval. List them, then fix them with audit entries if you want:

```bash
.venv/Scripts/python -m aiops.incidents repair-statuses          # dry run
.venv/Scripts/python -m aiops.incidents repair-statuses --apply
```

## 8. Run the application

### Option A: one process (recommended; production build)

```bash
.venv/Scripts/python -m uvicorn aiops.api.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**, sign in with the account from §7. The API also serves the built dashboard; interactive API docs are at `/docs`.

Expected start-up: the server answers within a few seconds; the detection models and embedding model load in the background (about 45 s on the dev laptop). The sidebar shows *Models: warming* and then *ready*; live sessions started earlier wait for it.

### Option B: dashboard with hot reload (development)

Keep the API from option A running, then in a second terminal:

```bash
npm --prefix dashboard run dev
```

Open **http://localhost:5173**. The Vite dev server proxies `/api` to port 8000, so sign-in cookies work unchanged.

### Expected ports

| Port | Service |
|---|---|
| 8000 | API + built dashboard (uvicorn) |
| 5173 | Vite dev server (option B only) |
| 3306 | MySQL (only with `docker-compose.yml` or your own MySQL) |

## 9. Check that it is running

```bash
curl -s http://127.0.0.1:8000/api/health
```

Expected (values vary): `{"status":"ok","pyarrow":true,"database":"sqlite","llm":{"enabled":false,...},"models":{"status":"ready",...},"cases_in_store":736}`.

A protected route must refuse anonymous access:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/api/incidents
```

Expected: `401`.

## 10. Verify the core functionality (about 3 minutes)

1. Open http://127.0.0.1:8000 → you are sent to **Sign in**. Submit an empty form (inline errors), then sign in.
2. **Incidents** → choose test case `RE1-OB__checkoutservice_cpu__1` → **Replay & investigate** → after a few seconds the incident page opens with `checkoutservice` as the top candidate and *CPU saturation* as the fault type (observed on 2026-11-02).
3. In **Recommended action**, add a comment and **Approve** → green notice; the audit trail shows your e-mail and a *dry run execution* entry.
4. **Reveal injected fault** → "top candidate is correct".
5. **Live monitoring** → case `RE2-OB__checkoutservice_cpu__2`, *60× faster* → **Start live session** → an incident card appears and is diagnosed (`checkoutservice`) within about 30 s of wall time.
6. **Evaluation** → charts and the test-split numbers load.
7. **Sign out** → you return to the sign-in page; going back to a protected page sends you to sign-in again.

## 11. Run the automated tests

System tests (units, security, API end to end, live mode; ~1–3 min; tests that need the case store skip themselves if it is missing):

```bash
.venv/Scripts/python -m pytest tests -q
```

Only the authentication/security tests (~10 s, no case store needed):

```bash
.venv/Scripts/python -m pytest tests/test_security.py -q
```

Dataset pipeline tests (~20 s, need the processed data):

```bash
.venv/Scripts/python -m pytest dataset_pipeline/tests -q
```

Dashboard static checks and build:

```bash
npm --prefix dashboard run lint
```

```bash
npm --prefix dashboard run build
```

Tests use a temporary SQLite database (set in `tests/conftest.py`), so they never touch `artifacts/aiops.db` or its accounts.

## 12. Run with MySQL (optional)

Create a database and user in your MySQL server, then:

```bash
export DATABASE_URL="mysql+pymysql://aiops_user:CHANGE_ME@localhost:3306/aiops"
.venv/Scripts/python -m uvicorn aiops.api.main:app --port 8000
```

Accounts must be created again in the new database (§7). With Docker, `docker compose up -d` starts MySQL and the API **(not tested; the compose file contains development-only passwords; change them before any shared use)**.

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `500` when opening an incident or starting a live session; `/api/health` shows `"pyarrow": false` | `.venv/pyvenv.cfg` was reset to `include-system-site-packages = false` (e.g. by re-running `python -m venv .venv`) on the dev laptop | set it back to `true`, restart the API |
| `ModuleNotFoundError: No module named 'aiops'` | command run from the wrong folder | `cd` to the repository root (it contains `aiops/`) |
| `ImportError` / "DLL load failed" for sklearn, SQLAlchemy or pyarrow on Windows | Application Control blocks a compiled wheel | see §3 (pinned versions, pure-Python SQLAlchemy, system pyarrow). Smart App Control verdicts change over time: if a library that loaded before is blocked, a `pip install --force-reinstall --no-deps <package>==<version>` or a nearby version often loads; check with the import command in §3 and run the tests |
| `[Errno 10048]` / "address already in use" on port 8000 | another server is running | use it, or find and stop it: `netstat -ano \| findstr :8000` then `taskkill /PID <pid>` (PowerShell: `Get-NetTCPConnection -LocalPort 8000`) |
| Dashboard at :5173 shows "Cannot reach the API server" | API not running on :8000 | start option A first |
| Sign-in page says "Too many failed sign-in attempts" | 5 failures in 15 min for that e-mail from this machine | wait the time shown, or restart the API (the limiter is in memory) |
| "Your session has expired" | idle > 120 min, 12 h passed, password changed or account disabled | sign in again |
| Cannot sign in at all | no account in this database | `python -m aiops.auth list`; create one (§7); remember `DATABASE_URL` selects the database |
| Forgotten password | | `python -m aiops.auth set-password --email …` |
| Sidebar stays on *Models: warming* | first start loads PyTorch and the embedding model | wait 30 s – 2 min; if it shows *failed*, check the API console |
| Embedding model download fails | no internet on first start | connect once, or copy the Hugging Face cache from another machine |
| MySQL: `Access denied` / `Unknown database` | wrong credentials or database not created | check `DATABASE_URL`; create the database and grant the user rights on it |
| MySQL: `Can't connect to MySQL server` | server not running / wrong host or port | start MySQL; check host:port; the API retries the connection on each request (`pool_pre_ping`) |
| API exits at start with "environment variable … must be an integer" | a numeric setting has a non-numeric value | fix or unset that variable |
| Sign-in works on http://localhost but not behind HTTPS proxy | `Secure` cookie needed / proxy strips cookies | set `AIOPS_COOKIE_SECURE=1`; serve the dashboard and API from the same origin |
| Page looks outdated after an update | browser cache | Ctrl+Shift+R; rebuild with `npm --prefix dashboard run build` |
| `npm install` fails | old Node | install Node 20+; delete `dashboard/node_modules` and retry |
| Live session shows *failed* | see the error text on the session page and the API console | usually missing case data or models; rebuild the relevant stage (§6) |

## 14. Clean up

Stop the servers with Ctrl+C in their terminals.

Remove demo incidents **and all accounts** (the SQLite file holds both; it is recreated empty on next start):

```bash
rm artifacts/aiops.db
```

Remove only build output and caches:

```bash
rm -rf dashboard/dist .pytest_cache
```

Remove dependencies entirely (re-install with §3–4):

```bash
rm -rf .venv dashboard/node_modules
```

Generated data (`artifacts/case_store`, `dataset_pipeline/data`) can be deleted and rebuilt with `python -m aiops.build_all` (long, §6).
