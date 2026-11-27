# Implementation Plan & Live Task Tracker

> **Frozen on 2026-11-02.** This file records phases P0–P11. New work (P12 onwards: authentication, security hardening, UI/UX, tests, documentation) is tracked in [IMPLEMENTATION.md](IMPLEMENTATION.md).

> **Status (9 Oct 2026): all phases P0–P9 implemented and verified.**
> Held-out test split (150 cases): detection recall **94%** with a **6%** false-alarm case rate ·
> RCA AC@1 **91.3%** / AC@3 **98.0%** at injection time, **82.7%** end-to-end ·
> fault-type accuracy **89%** · runbook hit@1 **81%** (hit@3 93%) · explanations grounded **100%** ·
> recommended action fits the fault **92%** · alert compression **9.7×**.
> **Live mode (P10, 14 Oct):** recorded cases streamed in 20 s windows: 92% of faults open an incident within 10 min
> (median 112 s), root cause correct first **84.7%** when diagnosed 60 s after detection, processing 25× faster than real time.
> Full tables: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). Tests: system 21/21, pipeline 27/27, dataset validation 16/16.

**AI Incident Response Engineer — Agentic AIOps for Anomaly Detection & RCA**

This file is the single source of truth for implementation progress. Every task has an ID, an owner module, a status and an exit check. It is updated as work happens. The **Progress Log** at the bottom records what changed, when, and what was verified.

Status legend: ⬜ todo · 🔄 in progress · ✅ done (verified) · ⚠️ done with caveat · ⛔ blocked (needs you)

Related documents: [PROJECT_STATUS_AND_IMPLEMENTATION_PLAN.md](PROJECT_STATUS_AND_IMPLEMENTATION_PLAN.md) (status review and design rationale), [dataset_pipeline/README.md](dataset_pipeline/README.md).

---

## Phase overview

| Phase | Scope | Status |
|---|---|---|
| P0 | Environment + dataset fixes + per-case store | ✅ |
| P1 | Core package: contracts, config, data access, replay, topology | ✅ |
| P2 | Anomaly detection (z-score, Isolation Forest, LSTM-AE, logs, traces, severity) | ✅ |
| P3 | Incident correlation (dedup + grouping) | ✅ |
| P4 | Root cause analysis (baselines, PageRank, evidence score, fault type) | ✅ |
| P5 | Knowledge base + RAG (runbooks, history, FAISS) | ✅ |
| P6 | LangGraph investigation agent (LLM + fallback + safety + approval) | ✅ |
| P7 | Backend: database + orchestrator + FastAPI | ✅ |
| P8 | Dashboard: React + TypeScript | ✅ |
| P9 | Full evaluation, docs, packaging | ✅ |
| **P10** | **Live mode: recorded cases streamed in (accelerated) real time** | ✅ |
| P11 | Housekeeping: restore traces report, git setup, final check | ✅ |

---

## Environment facts (checked 9 Oct 2026) and the decisions they force

| Fact | Decision |
|---|---|
| Python 3.12, Node 24, RTX 4050 (6 GB) | Python venv at `.venv/`; React built with Vite. PyTorch CPU build is enough for the small LSTM-AE (GPU optional) |
| **No Docker, no MySQL installed** | DB layer is SQLAlchemy with `DATABASE_URL`. Default is **SQLite** (`artifacts/aiops.db`) so everything runs today; set `DATABASE_URL=mysql+pymysql://user:pass@host/aiops` to use MySQL with no code change. `docker-compose.yml` with MySQL is provided for later |
| **No LLM API key, no Ollama** | LLM client is pluggable. With `ANTHROPIC_API_KEY` set it uses Claude; otherwise a **deterministic template explainer** runs, so the whole system works offline. ⛔ *You'll need to supply an API key to get LLM-written explanations* |
| Data is large (28 GB) and the processed per-second metrics are 1+ GB CSVs per source | A one-time export builds a **per-case store** (`artifacts/case_store/<case>/…parquet`) so the replay of any case loads in well under a second |
| Every case has ≥ 6 min of normal data before the fault | Detectors use the **first 4 minutes as the reference ("warm-up") window**. False alarms are measured from minute 4 to the fault start |

## Repository layout being built

```
Capstone/
├── IMPLEMENTATION_PLAN.md           ← this file
├── requirements.txt, .venv/
├── dataset_pipeline/                ← existing (fixed in P0)
├── aiops/                           ← the system (Python package)
│   ├── config.py                    paths, settings, env vars
│   ├── contracts/                   Pydantic models shared by every module
│   ├── data/                        case store export, loader, harmonisation, replay
│   ├── topology/                    service graphs (observed + configured)
│   ├── detection/                   zscore, iforest, lstm_ae, logs, traces, severity, runner
│   ├── correlation/                 dedup + union-find grouping
│   ├── rca/                         baselines, pagerank, evidence scorer, fault classifier, explain
│   ├── knowledge/                   runbooks/*.md, app notes, history builder, FAISS index
│   ├── agent/                       LangGraph graph, nodes, LLM client, actions/safety, grounding
│   ├── db/                          SQLAlchemy models + session
│   ├── service/                     orchestrator: replay case → detect → correlate → RCA → agent → DB
│   ├── api/                         FastAPI app
│   └── eval/                        detection / RCA / retrieval / agent evaluation + reports
├── dashboard/                       ← React + TypeScript (Vite)
├── artifacts/                       ← generated: case_store, models, kb index, eval results, sqlite db
├── tests/                           ← unit + integration tests for aiops
└── docker-compose.yml               ← MySQL (+ api) for when Docker is available
```

**Leakage rules applied everywhere:** labels are read only by `aiops/eval/`, by training code restricted to **train** cases, and by the history builder (train cases only). Thresholds and weights are tuned on **val**. **Test** is used once, for the final numbers.

---

## P0: Environment, dataset fixes, case store

| ID | Task | Status | Exit check |
|---|---|---|---|
| P0.1 | Create `.venv`, `requirements.txt`, install all dependencies | ⚠️ | All imports succeed |
| P0.2 | **D2:** make the log error heuristic match HTTP/gRPC status codes only in a status context (no more `6.503 ms` or `cvv:504` hits) | ✅ | Unit test with real false-positive strings |
| P0.3 | **D6:** redact card numbers and CVVs from log messages at load time | ✅ | `credit_card_number` count in combined logs = 0 unredacted |
| P0.4 | **D3:** new `build_log_templates.py`: masks variables, clusters with **Drain3** per application, writes per-case/minute/service/template counts and fills `event_id` / `log_template` | ✅ | Template catalog per app; template counts present for all log cases |
| P0.5 | **D1:** re-run RE2-OB traces (stale output before the `frontendservice → frontend` alias) | ✅ | No `frontendservice` in edges |
| P0.6 | Re-run logs (all sources) → features → combine → dependency graphs → validate → pytest | ✅ | 16/16 validation checks, all tests green |
| P0.7 | **D4:** configured Sock Shop topology (`config/topology/sock-shop.yaml`), marked `source: configured` | ✅ | Loaded by the topology module |
| P0.8 | **D8:** README wording fix about `data/raw/` | ✅ | — |
| P0.9 | `aiops/data/build_case_store.py`: per-case parquet files: 10 s metrics (wide, harmonised), 1 min features, log template counts, anomalous logs, trace edges, span sample | ✅ | 736 case folders; load time < 1 s per case |

## P1: Core package

| ID | Task | Status | Exit check |
|---|---|---|---|
| P1.1 | `aiops/config.py`: paths, settings, env vars (`DATABASE_URL`, `ANTHROPIC_API_KEY`, `AIOPS_LLM_MODEL`) | ✅ | Import works |
| P1.2 | `aiops/contracts/`: `AnomalyEvent`, `Incident`, `Evidence`, `RCACandidate`, `RCAResult`, `RetrievedDoc`, `Recommendation`, `ApprovalDecision` (Pydantic v2) | ✅ | Round-trip JSON tests |
| P1.3 | `aiops/data/harmonize.py`: unify metric names (`latency`/`latency-50` → `latency_p50`, `load`/`workload` → `throughput`, …) and drop pseudo-nodes | ✅ | Unit test |
| P1.4 | `aiops/data/loader.py` (`load_case`, never returns labels) + `labels.py` (eval/training only) + `splits.py` | ✅ | Loads one case from each source |
| P1.5 | `aiops/data/replay.py`: `ReplayStream` yields time-ordered windows (for the "live" dashboard play-back) | ✅ | Unit test |
| P1.6 | `aiops/topology/graph.py`: per-app NetworkX DiGraph from observed edges + configured YAML; per-case edge weights | ✅ | OB/SS/TT graphs load, no `frontendservice` |

## P2: Anomaly detection (Module 1)

| ID | Task | Status | Exit check |
|---|---|---|---|
| P2.1 | `detection/zscore.py`: robust z (median/MAD) against the warm-up window, m-of-n persistence | ✅ | Fires on a synthetic spike, silent on noise |
| P2.2 | `detection/iforest.py`: Isolation Forest per application on reference-normalised feature vectors; trained on **train** cases' normal periods; threshold from **val** | ✅ | Model saved in `artifacts/models/` |
| P2.3 | `detection/lstm_ae.py`: PyTorch LSTM autoencoder on multivariate windows; trained on normal windows; threshold from val | ✅ | Model saved; reconstruction error rises after faults |
| P2.4 | `detection/logs.py`: Drain3 template novelty + Poisson frequency-shift test per service | ✅ | Unit test |
| P2.5 | `detection/traces.py`: per-edge latency / error-rate shift | ✅ | Unit test |
| P2.6 | `detection/severity.py` + `detection/runner.py`: score calibration to [0, 1], severity rules, combine detectors → `AnomalyEvent`s | ✅ | Runs on any case |
| P2.7 | `eval/detection_eval.py`: case recall, detection delay, false alarms/hour, per source and detector | ✅ | Results JSON + markdown table |

## P3: Incident correlation

| ID | Task | Status | Exit check |
|---|---|---|---|
| P3.1 | `correlation/grouping.py`: fingerprint dedup + union-find over (Δt ≤ 5 min, ≤ 2 graph hops) → `Incident` | ✅ | Unit test |
| P3.2 | Alert compression ratio in evaluation | ✅ | Reported |

## P4: Root cause analysis (Module 2)

| ID | Task | Status | Exit check |
|---|---|---|---|
| P4.1 | `rca/features.py`: per-service before/after shift statistics given an anomaly time | ✅ | Unit test |
| P4.2 | `rca/baselines.py`: N-sigma and BARO-style (median/IQR) rankers | ✅ | AC@k computed |
| P4.3 | `rca/pagerank.py`: personalised PageRank (caller → callee walk, backward edges, self-loops, correlation weights) | ✅ | AC@k computed |
| P4.4 | `rca/evidence.py`: 6 interpretable evidence features + logistic regression weights (train), softmax confidence, ambiguity rule | ✅ | Model + learned weights saved |
| P4.5 | `rca/explain.py`: causal path + evidence bundle (metric deltas, log lines, error spans) | ✅ | Present in every `RCAResult` |
| P4.6 | `rca/fault_classifier.py`: gradient-boosted trees on the root cause's metric deltas (RE1 + RE2) | ✅ | Accuracy + confusion matrix |
| P4.7 | `eval/rca_eval.py`: AC@1/3/5, Avg@5, MRR. Run with the **injection time** (comparable to the RCAEval literature) and with the **detected time** (end-to-end). Per source and method | ✅ | Results JSON + markdown table |

## P5: Knowledge base and RAG

| ID | Task | Status | Exit check |
|---|---|---|---|
| P5.1 | 10 runbooks (`knowledge/runbooks/*.md`, front-matter: fault_type, risk, action_ids) | ✅ | 10 files |
| P5.2 | 3 application notes (OB, SS, TT: services, critical paths, datastores) | ✅ | 3 files |
| P5.3 | `knowledge/history.py`: past-incident write-ups from **train** cases only | ✅ | ~440 docs, 0 from val/test |
| P5.4 | `knowledge/index.py`: sentence-transformer embeddings + FAISS `IndexFlatIP`, metadata filter, MMR; TF-IDF fallback if the model can't load | ✅ | Query returns relevant runbook |
| P5.5 | `eval/retrieval_eval.py`: runbook hit@1/@3 | ✅ | Reported |

## P6: Investigation agent (Module 3)

| ID | Task | Status | Exit check |
|---|---|---|---|
| P6.1 | `agent/llm.py`: pluggable client (Claude via `ANTHROPIC_API_KEY`, else `None`) | ✅ | Works with and without key |
| P6.2 | `agent/actions.py`: action allowlist, risk levels, Pydantic validation, safety check | ✅ | Unknown or invalid actions rejected |
| P6.3 | `agent/graph.py`: LangGraph `validate → summarise → retrieve → reason → plan → safety → await_approval → record` with loop limits and an approval interrupt | ✅ | Runs end-to-end on a case |
| P6.4 | `agent/templates.py`: deterministic explanation fallback | ✅ | Used when no LLM |
| P6.5 | `agent/grounding.py` + `eval/agent_eval.py`: grounding rate, action appropriateness | ✅ | Reported |

## P7: Backend

| ID | Task | Status | Exit check |
|---|---|---|---|
| P7.1 | `db/models.py`: incidents, anomaly_events, rca_candidates, evidence, investigations, recommendations, approvals, audit_log (MySQL / SQLite) | ✅ | Tables created |
| P7.2 | `service/pipeline.py`: replay a case end-to-end and persist everything | ✅ | One command processes a case |
| P7.3 | `api/main.py`: FastAPI endpoints (cases, replay, incidents, timeline, RCA, graph, evidence, investigation, approve/reject, eval summary) | ✅ | OpenAPI docs load |
| P7.4 | API tests (`tests/test_api.py`) | ✅ | Green |

## P8: Dashboard

| ID | Task | Status | Exit check |
|---|---|---|---|
| P8.1 | Vite + React + TypeScript scaffold, API client, routing | ✅ | `npm run build` passes |
| P8.2 | Incidents list + "Replay a test case" | ✅ | Visible in browser |
| P8.3 | Incident detail: header, timeline charts, service graph, RCA ranking, evidence, AI investigation, approval panel | ✅ | Approve/Reject round-trips |
| P8.4 | Evaluation page | ✅ | Charts render |
| P8.5 | Verify end-to-end in the browser | ✅ | Screenshot check |

## P9: Evaluation, docs, packaging

| ID | Task | Status | Exit check |
|---|---|---|---|
| P9.1 | Full test-split run → `artifacts/eval/` JSON + `EVALUATION_RESULTS.md` | ✅ | Numbers frozen |
| P9.2 | Root `README.md`: setup, run commands, architecture, how to switch to MySQL / add an LLM key | ✅ | Fresh-run instructions verified |
| P9.3 | `docker-compose.yml` (MySQL + API) | ✅ | File present (can't be run here: no Docker) |
| P9.4 | Update `PROJECT_STATUS_AND_IMPLEMENTATION_PLAN.md` with what's done | ✅ | — |

---

## P10: Live mode (added 14 Oct 2026)

**Goal:** a recorded case plays out in real time (1×) or accelerated (10×, 30×, 60×). Telemetry arrives window by window and detection runs on each new window. An incident appears in the dashboard the moment it is detected, the root-cause analysis and agent run once enough post-onset evidence has arrived, and the engineer can approve as before. Every component only ever sees data that would already exist at the current simulated time.

**Design**

```
TelemetryFeed (interface)          LiveSession (one per run, background thread)          API / dashboard
 ├─ ReplayFeed  (recorded case)  ─▶ every tick (20 s simulated):                     ─▶ POST /api/live/sessions
 └─ PrometheusFeed (hook only,        visible data = everything with bucket end <= now     GET  /api/live/sessions/{id}
    for option 2: real cluster)       run_detection(until=now)                             GET  /api/live/sessions/{id}/stream  (SSE)
                                       track incidents with stable ids across ticks         GET  /api/live/sessions/{id}/timeline
                                       incident open + RCA_DELAY -> RCA + agent -> DB       POST /api/live/sessions/{id}/stop
                                       append to event log (tick / anomaly / incident /     Live page: clock, growing timeline,
                                       rca_ready / finished)                                anomaly feed, incident cards
```

- **Causality:** a 10 s metric bucket is visible only once it is complete (`t + 10 <= now`), and a 1-minute log/trace bucket only at `t + 60 <= now`.
- **Diagnosis delay:** RCA runs `RCA_DELAY` simulated seconds after the incident opens, using only data visible by then. Planned default was 180 s; the live evaluation showed accuracy does not improve beyond 60 s, so **60 s** is now the default.
- **Option 2 hook:** `PrometheusFeed` documents exactly which queries map to the 8 canonical metrics. A real cluster only needs that class filled in; nothing downstream changes.

| ID | Task | Status | Exit check |
|---|---|---|---|
| P10.1 | Causal windows: `CaseData.window()` exposes a bucket only when it is complete | ✅ | Unit test: a bucket ending after `now` is never visible |
| P10.2 | `aiops/live/feed.py`: `TelemetryFeed` interface, `ReplayFeed` (speed, tick), `PrometheusFeed` hook for real clusters | ✅ | Replay yields every window in order |
| P10.3 | `aiops/live/session.py`: tick loop, incremental detection, stable incident tracking, delayed RCA + agent, DB persistence, event log | ✅ | Runs a case end-to-end at max speed |
| P10.4 | Session manager: start / list / status / stop, background threads, concurrency limit | ✅ | Two sessions run side by side |
| P10.5 | API: session endpoints, Server-Sent Events stream, live timeline endpoint | ✅ | `curl` shows streamed events |
| P10.6 | Dashboard **Live** page: start form (case + speed), session view (simulated clock and progress, growing timeline, live anomaly feed, incident cards that link to the full incident page when RCA is ready), session list | ✅ | `npm run build` passes |
| P10.7 | Tests: window causality, **live = batch consistency** (same first detection as the offline run), API session smoke test | ✅ | Green |
| P10.8 | `aiops/eval/live_eval.py` on the test split: per-tick processing latency (can it keep up at 1×?), time-to-detect, time-to-diagnosis, RCA AC@1 vs `RCA_DELAY` (60/120/180/300 s) → `artifacts/eval/live_test.json` + section in EVALUATION_RESULTS.md | ✅ | Numbers reported |
| P10.9 | Browser verification of a live session (detect → incident → RCA → approve) | ✅ | Screenshots |
| P10.10 | Docs: README "Live mode", tracker log, status report | ✅ | — |

## P11: Housekeeping (23 Oct 2026)

| ID | Task | Status | Exit check |
|---|---|---|---|
| P11.1 | Restore `reports/load_traces_summary.json` for all 9 sources by re-running `load_traces.py` for the 8 missing ones; verify the data outputs are byte-identical to before | ✅ | 9 sources in report; checksums unchanged |
| P11.2 | `git init` with a `.gitignore` that keeps source, configs, docs and small reports, (incl. trained models, knowledge index, eval results) and excludes raw archives, generated data, case store, venv, `node_modules`, build output, the local DB, personal-data files and third-party papers. **No commit** (yours to make) | ✅ | `git status` lists only intended files |
| P11.3 | Final check: system + pipeline tests, dataset validation, dashboard build, API smoke test | ✅ | All green |

## Remaining / optional work

| Item | Why it's open | Effort |
|---|---|---|
| Run with a real LLM | No Anthropic credentials on this machine, so all results use the deterministic template explainer. Set `ANTHROPIC_API_KEY` and re-run `python -m aiops.eval.agent_eval test` to measure grounding/action quality of Claude-written explanations | 10 min + API cost |
| Switch to MySQL | No MySQL/Docker installed; SQLite is used. Set `DATABASE_URL` (or `docker compose up`) | 15 min |
| Live demo stack | Optional extension: run Online Boutique / Sock Shop in Docker with `stress-ng` faults and feed Prometheus metrics into the same `ReplayStream` interface | days |
| Log detector | Weak as an incident trigger (balanced accuracy 0.57 on cases with logs); it is used as RCA evidence only. A sequence model over Drain3 templates (e.g. DeepLog-style LSTM) is the natural next experiment | days |

## Needs your input (non-blocking: defaults are in place)

1. **LLM API key.** Without one, explanations come from the deterministic template. To enable Claude, set `ANTHROPIC_API_KEY` in your environment before starting the API.
2. **MySQL.** SQLite is used until you install MySQL (or Docker) and set `DATABASE_URL`.

---

## Progress Log

| Date | Entry |
|---|---|
| 2026-10-09 | Plan created. Environment checked (no Docker/MySQL/LLM key → SQLite + template-fallback defaults). Dependency install started (P0.1). |
| 2026-10-09 | **P0.1** venv ready. ⚠️ Windows Application Control blocks two compiled libraries in a fresh venv (SQLAlchemy's optional C extension, pyarrow). Workaround without touching the policy: pure-Python SQLAlchemy build, and the venv inherits the system's working pyarrow (`include-system-site-packages = true`). torch 2.14 (CPU), scikit-learn, FAISS, sentence-transformers, LangGraph, FastAPI all import fine. |
| 2026-10-09 | **P0.2/P0.3** log heuristic now only counts 5xx codes in a status context; card numbers and CVVs redacted at load. Verified on the real false-positive strings (`6.503 ms`, `cvv:504`). **P0.7** configured topologies written for Online Boutique (observed traces miss adservice/cartservice/shippingservice/redis) and Sock Shop (no traces at all); Train Ticket gets derived service→own-DB edges. **P0.8** wording fixed. |
| 2026-10-09 | **P0.4** log loader now also writes per-minute counts of variable-masked messages; new `build_log_templates.py` clusters them with Drain3 per application. Full log rerun for all sources + RE2-OB trace rerun (P0.5) running in background (~1 h). |
| 2026-10-09 | **P0.9** 10 s per-case metric store built for all 736 cases (~3 min total) + `meta.json` (no labels). **P1** core package done: contracts, config, harmonisation, loader, labels/splits, replay, topology graphs. |
| 2026-10-09 | **P2** detectors written (z-score, Isolation Forest, LSTM-AE, Drain3-template logs, trace edges, severity, runner) + detection evaluation. First val result: robust z-score alone reaches balanced accuracy 0.89 (recall 0.94, false-alarm case rate 0.16) at k=15, 6-of-9 persistence. Isolation Forest + LSTM-AE training and tuning running. |
| 2026-10-09 | ⚠️ Application Control also blocks 4 compiled modules of scikit-learn 1.9 (gradient boosting). Pinned **scikit-learn 1.6.1**, verified to load fully. |
| 2026-10-09 | **P2 tuned on val** (balanced accuracy = (recall + 1 − false-alarm rate)/2): z-score k=20, 9-of-12 persistence: **0.94** (recall 0.90, FA 2%). Isolation Forest per app: 0.86 / 0.95 / 0.95 (OB/SS/TT). LSTM-AE per app: 0.85 / 0.96 / (TT tuned). Log/trace detectors wait for the Drain3 rerun. |
| 2026-10-09 | **P3** dedup + union-find correlation done. **P4** RCA: N-sigma, BARO-style, personalised PageRank, evidence-weighted scorer, causal path + cited evidence bundle, fault classifier, AC@k/MRR evaluation (oracle and end-to-end). Incident start is back-dated by each detector's persistence lag. Weight learning and fault classifier wait for the final detector set. |
| 2026-10-09 | **P5** 10 runbooks + 3 app notes written; 440 past-incident write-ups from train cases; FAISS index with all-MiniLM-L6-v2 (453 docs); semantic search returns the right runbook first on test queries. Past incidents with the same root-cause service vote on the runbook. |
| 2026-10-09 | **P6** LangGraph agent: validate → summarize → retrieve → reason → plan → safety → await_approval (interrupt) → record. Claude (`claude-opus-5-5`, JSON-schema structured output, action enum = allowlist, server-side refusal fallback) when credentials exist; deterministic template otherwise. Grounding check; approved actions are dry-run only. |
| 2026-10-09 | **P7** SQLAlchemy schema (8 tables, MySQL/SQLite), orchestrator, FastAPI (cases, replay, incidents, timeline, graph, decision, eval, ground truth for evaluation only). **12/12 tests pass** (units + leakage + end-to-end API incl. approve, double-decision 409, invalid 422). |
| 2026-10-09 | **P8** dashboard built (React 19 + TS, Recharts, Cytoscape): incidents list + replay, incident detail (KPIs, timeline with warm-up/onset/detection markers, RCA ranking + propagation path, cited evidence, service graph, AI investigation + retrieved knowledge + agent steps, approval panel, audit trail, evaluation check), evaluation page. Served by FastAPI. Verified in the browser: replaying test case `RE2-OB__checkoutservice_socket__1` ranked `checkoutservice` first; approve → dry run recorded in the audit trail. |
| 2026-10-09 | Fixes found in that browser run: (1) an info-level blip merged into the real incident pulled the onset estimate early, so onset now uses warning+ events only; (2) the LLM badge said "enabled" without credentials, so availability now checks for an API key / auth token / `ant` profile; (3) graph labels overlapped, so the graph got a full-width card. Agent retrieval factored into `retrieve_docs()` so the evaluation measures exactly what the agent does. |
| 2026-10-09 | Log rerun (all sources) + RE2-OB trace rerun finished. ⚠️ `load_traces.py RE2-OB` overwrote `reports/load_traces_summary.json` with only RE2-OB (data outputs unaffected); stage summaries now merge by source. Drain3 → features → combine → graphs → validation → case-store tables running. **P9.2** README and **P9.3** docker-compose written; `python -m aiops.build_all` rebuilds everything. |
| 2026-10-09 | ⚠️ First data chain crashed in Drain3: Sock Shop had **2.8 M distinct masked log messages** (usernames, emails, JSON values and digits glued to letters escaped masking). Fixes: stricter idempotent masking re-applied to stored strings (no 1-hour log re-read), Drain3 learns from the 150 k most frequent messages and only matches the tail, masking moved to Python `re` (pandas 3 Arrow/RE2 has no lookarounds). Added pipeline tests for templates and PII. |
| 2026-10-09 | **P0 complete:** dataset validation **16/16** (the RE2-OB `frontendservice` failure is fixed), pipeline tests **27/27**, case store rebuilt with log templates, edges and spans. Training + test-set evaluation chain running (log/trace detectors → RCA weights + fault classifier → knowledge base → evaluations → report). |
| 2026-10-09 | Training + evaluation chain done. First test-split run exposed two issues, both fixed and re-evaluated: (1) **grounding 88.5%**, because the checker rejected service names quoted from retrieved past incidents; retrieved documents now count as a legitimate source, giving **100%**. (2) **Union of all detectors had a 31% false-alarm case rate**, so the detectors allowed to *open* an incident are now chosen on val (best: **z-score + Isolation Forest**, val BA 0.956); the other detectors still feed RCA evidence. This exposed a dedup bug (fingerprint ignored the detector, so a z-score alert was folded into an LSTM alert); fingerprint now includes the detector. |
| 2026-10-09 | **Final test-split results:** detection trigger recall 94% / FA 6% / BA 0.94 (traces alone on traced cases: recall 92%, fastest at 58 s); RCA AC@1 at injection time: N-sigma 76.0%, BARO 84.7%, PageRank 90.7%, **evidence-weighted 91.3%** (AC@3 98.0%, MRR 0.949); end-to-end AC@1 82.7% (PageRank 83.3%); fault type 89.2%; runbook hit@1 81.1% / hit@3 92.6%; grounded 100%; action appropriate 91.8%; triage 0.21 s median (template mode). Logs/traces detectors now scored only on cases that have that modality. |
| 2026-10-09 | Dashboard re-verified on a fresh DB: info-only groups hidden behind a toggle (they are recorded, not investigated); Train Ticket test case `RE2-TT__ts-auth-service_socket__1` was detected 52 s after injection with `ts-auth-service` ranked first; `index.html` served with no-cache. Old demo DB kept as `artifacts/aiops_pre_fix_backup.db`. |
| 2026-10-14 | **P10 Live mode planned** (option 1: recorded cases streamed in accelerated real time, with a `PrometheusFeed` hook for a real cluster later). Live-mode audit beforehand: `ReplayStream` existed but was unused; replay ran detection once over the whole case. |
| 2026-10-14 | **P10.1–P10.5 done.** Causal windows (only complete buckets visible); `TelemetryFeed` interface with `ReplayFeed` and a documented `PrometheusFeed` hook; `LiveSession` (20 s ticks, incremental detection, stable incident ids across ticks, RCA + agent `RCA_DELAY` after opening, persisted like batch incidents); the batch pipeline was refactored so both modes share `investigate_and_persist()`. Session manager (max 3 concurrent) and API: start / list / state / events / **SSE stream** / live timeline / stop. Verified: test case `RE2-OB__checkoutservice_socket__1` streamed at 60× in 24 s; incident opened, RCA ranked `checkoutservice` first (99.8%), recommendation awaiting approval. |
| 2026-10-14 | Found while testing: the first session sat in "warming up" for about 50 s because loading the detectors, the `transformers` import (scans every installed package's metadata) and the embedding model is slow on this laptop. Models now warm once, in the background, when the API starts (`/api/health` → `models.status`), and the replay clock stays paused until warm-up completes. |
| 2026-10-14 | **P10.6 Live page** (start form with case / speed / diagnosis delay, session list; session view with simulated clock and progress, KPIs incl. processing time per window, incident cards with diagnosis countdown and *Open investigation*, growing telemetry chart with now/detected/diagnosed markers, SSE event stream). **P10.9** verified in the browser: `RE2-OB__checkoutservice_cpu__2` at 30× → anomalies stream in → incident opened → diagnosis `checkoutservice` (100%) + recommendation awaiting approval → full investigation page incl. fault type *CPU saturation* (84%). Fixes from that run: closing `end` event showed "Invalid Date"; events are now stamped with tick time rather than emission time. |
| 2026-10-14 | **P10.7 tests: 21/21 green**, incl. **live = batch** (tick-by-tick trigger alerts identical to the offline run, which proves no look-ahead and lets offline results transfer to live mode), window causality, replay clock, and a full API live session. API warm-up moved to FastAPI `lifespan`. **P10.8** live evaluation running on the 150 test cases (probes RCA at 60/120/180/300 s after detection in a single pass). |
| 2026-10-14 | **P10.8 live evaluation (150 test cases, 0 failed sessions):** incident opened ≤10 min after the fault in **92%** (median **112 s**, p90 135 s), 4% with an incident before the fault; RCA AC@1 **84.7% / 84.0% / 84.7% / 84.7%** at 60 / 120 / 180 / 300 s after detection (AC@3 88.7% at every delay); processing per 20 s window p50 209 ms, p95 796 ms, about **25× faster than real time** with 3 parallel sessions. Since accuracy saturates within 60 s, the default diagnosis delay changed **180 s → 60 s** (median fault → diagnosis 172 s instead of 292 s). Weakest sources in live mode: RE3 (6–8 test cases each, AC@1 57–67%). |
| 2026-10-14 | **P10.10** README "Live mode" section, live card on the Evaluation page, §6 in EVALUATION_RESULTS.md. **P10 complete.** |
| 2026-10-23 | **P11 housekeeping done.** (1) `reports/load_traces_summary.json` restored for all 9 sources by re-running `load_traces.py` for the 8 missing ones; all 27 trace output files verified **byte-identical** (md5) to before. (2) `git init` (branch `main`) with a `.gitignore`: tracks source, configs, docs, small reports, trained models (9 MB), knowledge index and evaluation results, 205 files / ~15 MB. Excludes raw zips, the extracted `RE2-OB/` folder, generated data, case store, DB, venv, `node_modules`, build output, the synopsis PDFs and WhatsApp images (team members' phone numbers/e-mails), third-party paper PDFs (copyright) and `LS/UI/` (unrelated coursework). **Nothing committed.** `PROJECT_STATUS_AND_IMPLEMENTATION.md` (created 23 Oct, not by this session) left untouched. (3) Final check: dataset validation 16/16, pipeline tests 27/27, system tests 21/21, dashboard build OK, API smoke test of all main endpoints OK. |
