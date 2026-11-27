# AI Incident Response Engineer — Project Status & Implementation

> **Superseded on 2026-11-02 by [PROJECT.md](PROJECT.md)** (which also covers authentication and the P12 changes). Kept unchanged below for reference.

*An Agentic AIOps System for Anomaly Detection and Root Cause Analysis in Microservices*

| | |
|---|---|
| Status date | 23 October 2026 |
| Team | Mansi Bagal (Anomaly Detection) · Pranav Raikar (RCA Agent) · Krishna Singh (Agentic Orchestration, LLM, Dashboard) |
| Guide | Pranali Kosamkar |
| Overall status | ✅ **Implemented, tested and evaluated end to end, including live mode** |
| Code | ~5,000 lines Python (`aiops/`, 57 files) · ~2,100 lines Python data pipeline · ~1,200 lines React/TypeScript dashboard |
| Tests | System **21/21** · Data pipeline **27/27** · Dataset validation **16/16** |

This document describes the system as built. For the task-by-task history see [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); for every result table see [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md); for setup see [README.md](README.md). The earlier pre-implementation review is kept in [PROJECT_STATUS_AND_IMPLEMENTATION_PLAN.md](PROJECT_STATUS_AND_IMPLEMENTATION_PLAN.md).

---

## 1. Summary

The system monitors a microservice application through its **metrics, logs and traces**. It **detects** abnormal behaviour, **groups** related alerts into one incident, **ranks the likely root-cause service**, **retrieves** the matching runbook and similar past incidents, and has an **AI agent explain** the cause and **recommend** an action. An **engineer approves or rejects** that action.

It runs on the public **RCAEval** benchmark: 736 real fault-injection experiments on three microservice systems (Online Boutique, Sock Shop, Train Ticket), each with a known injected fault. Cases can be analysed in one go (batch) or **streamed live**, as if the failure were happening now.

### Headline results (150 held-out test cases, never used for training or tuning)

| Capability | Result |
|---|---|
| Anomaly detection | **94%** of faults caught within 5 min · false alarm before the fault in **6%** of cases |
| Root cause at injection time (standard RCAEval protocol) | correct service ranked **first 91.3%**, in **top-3 98.0%** (baselines: N-sigma 76.0%, BARO-style 84.7%) |
| Root cause, fully end to end (own detection decides when it started) | **82.7%** first |
| Live mode (streamed in 20 s windows) | incident opened in **92%** of cases, median **112 s** after the fault · root cause first **84.7%** when diagnosed 60 s after detection |
| Fault-type classification | **89.2%** |
| Alert correlation | ~**9.7** raw alerts → 1 incident |
| Knowledge retrieval | correct runbook ranked first **81.1%**, top-3 **92.6%** |
| AI explanations grounded in evidence | **100%** |
| Recommended action fits the injected fault | **91.8%** |
| Speed | live processing ~**25× faster than real time**; triage (RCA + agent) median 0.2 s |

---

## 2. Status against the project overview

| Overview component / step | Status | Implemented in |
|---|---|---|
| 1. Data collection (metrics + logs + traces) | ✅ | `dataset_pipeline/`, `aiops/data/` |
| 2. Anomaly detection | ✅ | `aiops/detection/` |
| 3. Incident correlation | ✅ | `aiops/correlation/` |
| 4. Root cause analysis (rank faulty services) | ✅ | `aiops/rca/`, `aiops/topology/` |
| 5. AI investigation (evidence + runbooks) | ✅ | `aiops/knowledge/`, `aiops/agent/` |
| 6. Recommended action (explain + suggest fix) | ✅ | `aiops/agent/` |
| 7. Human approval | ✅ | `aiops/agent/graph.py`, `aiops/service/pipeline.py`, dashboard |
| Metrics / log / trace analysis | ✅ | z-score, Isolation Forest, LSTM-AE; Drain3 log templates; trace-edge detector |
| RAG knowledge base | ✅ | 10 runbooks, 3 app notes, 440 past incidents, FAISS |
| Dashboard | ✅ | `dashboard/` (React + TypeScript) |
| **Live data** | ✅ simulated live (streamed replay) · ⏳ real cluster: interface ready, not connected | `aiops/live/` |

**Synopsis objectives**

| Objective | Status |
|---|---|
| 1. Monitoring and data-processing system that detects abnormal behaviour | ✅ Pipeline + 5 detectors + live streaming |
| 2. Agentic framework coordinating analysis, correlation, reasoning, recommendations | ✅ LangGraph agent over correlation + RCA + RAG |
| 3. RCA agent using dependencies, logs, metrics, traces | ✅ Graph-aware, evidence-weighted RCA + fault classifier |
| 4. Interactive incident-response system with dashboard, feedback and approval | ✅ FastAPI + database + dashboard with approval and audit |

**Technology stack as built:** Python 3.12 · PyTorch · scikit-learn · Drain3 · NetworkX · LangGraph · FAISS + sentence-transformers · FastAPI · SQLAlchemy (SQLite now, MySQL-ready) · React + TypeScript (Vite, Recharts, Cytoscape) · Claude API (optional).

---

## 3. Architecture

```
 RCAEval archives (9 zips, 736 cases)
        │  dataset_pipeline/  (clean, mask, redact, Drain3, features, splits, validation)
        ▼
 Per-case store  artifacts/case_store/<case>/   (10 s metrics, 1-min log templates, trace edges, logs, spans; NO labels)
        │
        ├── Batch replay ──────────────┐
        └── Live mode: TelemetryFeed ──┤  every 20 s: only data that already exists "now"
             (ReplayFeed; PrometheusFeed hook)
                                       ▼
 ┌────────────────────────────────────────────────────────────────────────────────────┐
 │ 1 Detection   z-score · Isolation Forest · LSTM autoencoder · log templates · traces │
 │ 2 Correlation dedup + union-find over time and graph distance → Incident            │
 │ 3 RCA         per-service evidence → N-sigma / BARO / PageRank / evidence-weighted  │
 │               + causal path + numbered evidence + fault-type classifier             │
 │ 4 Knowledge   FAISS search over runbooks, app notes, past incidents                 │
 │ 5 Agent       LangGraph: validate → summarise → retrieve → reason → plan → safety   │
 │               → await approval (pause) → record (dry run)                           │
 └────────────────────────────────────────────────────────────────────────────────────┘
                                       ▼
 FastAPI ⇄ database (incidents, events, RCA, evidence, investigations, recommendations, approvals, audit)
                                       ▼
 React dashboard: Live monitoring · Incidents · Incident detail (approve/reject) · Evaluation
```

**Data split:** 440 train / 146 validation / 150 test cases, assigned per case and stratified by source and fault type. Models are trained on train, thresholds and choices are tuned on validation, and test is used only for final numbers. Ground truth is read only by evaluation and training code.

---

## 4. Implementation by module

### 4.1 Data layer — `dataset_pipeline/`, `aiops/data/`

| Item | What it does |
|---|---|
| Streaming loaders | Read metrics, logs and traces straight from the zip archives (no 40 GB extraction) |
| Harmonisation | Different benchmark generations name metrics differently; all are mapped to 8 canonical metrics: cpu, mem, latency_p50, latency_p90, throughput, error, disk_io, sockets |
| Log processing | Error flag counts HTTP 5xx only in a status context; card numbers/CVVs redacted; variable parts masked; **Drain3** turns millions of lines into templates (OB 128, SS 455, TT 237) |
| Topology | Observed call graph from traces + documented architecture for services that emit no traces (and for Sock Shop, which has none) |
| Case store | One folder per case with parquet tables; `meta.json` deliberately excludes the answer |
| Causal windows | `CaseData.window(t0, now)` exposes a time bucket only once it is complete — used by live mode |

### 4.2 Anomaly detection — `aiops/detection/` (Module 1)

Each service is compared with its own first 4 minutes (warm-up baseline).

| Detector | Method | Role |
|---|---|---|
| z-score | Robust z = (x − median) / scale, alert on 9 of 12 points above k = 20 | Incident trigger |
| Isolation Forest | Per application, trained on normal data only | Incident trigger |
| LSTM autoencoder (PyTorch) | Reconstructs 2-minute windows; high error = anomaly | Evidence |
| Log detector | New / spiking / vanishing Drain3 templates (Poisson test) | Evidence |
| Trace detector | Latency and error-rate jumps on caller→callee edges | Evidence |

- Thresholds and persistence are tuned on validation (balanced accuracy objective).
- **Which detectors may open an incident** was chosen by testing all 31 combinations on validation; z-score + Isolation Forest won. The others still feed RCA evidence.
- Severity (info / warning / critical) uses transparent rules; info-only groups are recorded but not investigated.

### 4.3 Incident correlation — `aiops/correlation/`

Repeated alerts from the same detector are de-duplicated. Alerts within 5 minutes **and** within 2 hops in the service graph are merged (union-find). Result: ~9.7 raw alerts per incident.

### 4.4 Root cause analysis — `aiops/rca/` (Module 2)

- **Per-service evidence:** how far each metric shifted after the anomaly started, when the service first deviated, which anomalous services call it, whether logs/traces flag it, and whether it looks like a *victim* (only latency up, own resources normal).
- **Four ranking methods:** N-sigma and BARO-style (baselines), personalised PageRank walk over the call graph, and the **evidence-weighted ranker** (logistic regression trained on train cases; learned weights are reported).
- **Output:** ranked candidates with confidence and reason codes, propagation path (e.g. frontend → checkout → payment), numbered evidence (E1, E2, …), and a status (completed / ambiguous / insufficient evidence).
- **Fault-type classifier:** gradient-boosted trees over the root service's metric shifts (CPU, memory, disk, delay, loss, socket).

### 4.5 Knowledge base (RAG) — `aiops/knowledge/`

10 runbooks (with risk level and allowed actions), 3 application notes, and 440 past-incident write-ups generated **only from training cases**. Embedded with sentence-transformers (all-MiniLM-L6-v2) into a FAISS index, with metadata filters and MMR re-ranking. Past incidents with the same root-cause service can vote on the runbook.

### 4.6 Investigation agent — `aiops/agent/` (Module 3)

- **LangGraph workflow:** validate → summarise evidence → retrieve → reason → plan → safety gate → **await approval** (graph pauses) → record.
- **LLM:** Claude (`claude-opus-5-5`, JSON-schema structured output, action restricted to an allowlist) when an API key is set; otherwise a deterministic template explainer. The LLM only explains the RCA result; it never chooses the root cause.
- **Grounding check:** every service, metric and evidence id in the explanation must come from the evidence or retrieved documents. An ungrounded LLM answer is replaced by the template.
- **Safety:** 9 allowlisted actions with fixed risk levels (low → high); restarts on datastores are blocked; above-low risk needs approval; **approved actions are recorded as a dry run, never executed**.

### 4.7 Backend — `aiops/api/`, `aiops/db/`, `aiops/service/`

- **Database (8 tables):** incidents, anomaly events, RCA results and candidates, evidence, investigations, recommendations, approvals, audit log. SQLite by default; MySQL via `DATABASE_URL`.
- **FastAPI endpoints:** cases, batch replay, incidents, timeline, service graph, approve/reject, evaluation summary, ground truth (evaluation only), and all live-mode endpoints. It also serves the built dashboard.
- Batch and live modes share the same `investigate_and_persist()` code path.

### 4.8 Live mode — `aiops/live/`

| Part | Function |
|---|---|
| `TelemetryFeed` | Interface: "what telemetry exists at time *now*?" |
| `ReplayFeed` | Plays a recorded case at 1×, 10×, 30× or 60× |
| `PrometheusFeed` | Documented hook for a real cluster (queries for all 8 metrics, logs via Loki, traces via Jaeger) |
| `LiveSession` | Every 20 s: detect on visible data → stream new anomalies → open/track incidents with stable ids → after 60 s run RCA + agent → persist |
| Session manager + API | Start / list / stop sessions; **Server-Sent Events** stream; live timeline |
| Model warm-up | Models load once in the background when the API starts |

A test proves that live alerts are **identical** to the offline run, so live mode never sees the future and offline results apply to it.

### 4.9 Dashboard — `dashboard/`

| Page | Shows |
|---|---|
| **Live monitoring** | Start a session (case, speed, diagnosis delay); simulated clock, progress, growing telemetry chart with *now / detected / diagnosed* markers, live event stream, incident cards with diagnosis countdown |
| **Incidents** | Actionable incidents (low-severity groups behind a toggle); "Replay & investigate" for instant batch analysis |
| **Incident detail** | KPIs, telemetry timeline, root-cause ranking + propagation path, numbered evidence, service graph, AI explanation + retrieved runbook/past incidents + agent steps, **approve/reject panel**, audit trail, "reveal injected fault" check |
| **Evaluation** | All test-set results as charts and tables |

---

## 5. Results (test split, 150 cases)

### Anomaly detection

| Detector | Recall (≤5 min) | False-alarm case rate | Balanced accuracy | Median delay |
|---|---|---|---|---|
| z-score | 85.3% | 2.0% | 91.7% | 95 s |
| Isolation Forest | 86.0% | 4.7% | 90.7% | 96 s |
| LSTM autoencoder | 88.0% | 12.7% | 87.7% | 78 s |
| Logs (cases with logs) | 48.0% | 33.3% | 57.3% | 78 s |
| Traces (cases with traces) | 92.0% | 24.0% | 84.0% | 58 s |
| Union of all detectors | 98.0% | 31.3% | 83.3% | 67 s |
| **Incident trigger: z-score + Isolation Forest** | **94.0%** | **6.0%** | **94.0%** | 93 s |

### Root cause analysis

| Method | AC@1 (injection time) | AC@3 | MRR | AC@1 end-to-end |
|---|---|---|---|---|
| N-sigma (baseline) | 76.0% | 94.0% | 0.849 | 70.7% |
| BARO-style (baseline) | 84.7% | 97.3% | 0.904 | 74.0% |
| PageRank walk | 90.7% | 97.3% | 0.945 | 83.3% |
| **Evidence-weighted (ours)** | **91.3%** | **98.0%** | **0.949** | 82.7% |

### Live mode

| Diagnosis delay after detection | AC@1 | AC@3 | Median fault → diagnosis |
|---|---|---|---|
| **60 s (default)** | **84.7%** | 88.7% | **172 s** |
| 120 s | 84.0% | 88.7% | 232 s |
| 180 s | 84.7% | 88.7% | 292 s |
| 300 s | 84.7% | 88.7% | 396 s |

Incident opened within 10 min in 92% of cases (median 112 s after the fault); 0 of 150 sessions failed; processing per 20 s window p50 209 ms / p95 796 ms.

### Retrieval and agent

Runbook hit@1 81.1%, hit@3 92.6% · most similar past incident has the same root service 77.9% · explanations grounded 100% · action fits the fault 91.8% · 0 safety-gate blocks · triage median 0.21 s.

---

## 6. How to use it

### Setup (once)

```bash
python -m venv .venv
```

```bash
.venv/Scripts/python -m pip install -r requirements.txt
```

To rebuild everything from the raw archives (data → models → knowledge base → evaluation → report):

```bash
.venv/Scripts/python -m aiops.build_all
```

### Run

```bash
.venv/Scripts/python -m uvicorn aiops.api.main:app --port 8000
```

Open **http://localhost:8000** and wait for **Models: ready** in the sidebar (about 1–2 minutes after start).

### Typical workflow

1. **Live monitoring** → pick a test case, speed 30×, diagnosis delay 60 s → **Start live session**.
2. Watch: the first 4 minutes are the baseline. Anomalies then appear in the event stream, an incident card opens, and about 60 s later it shows the root cause and recommendation.
3. **Open investigation →** review the ranking, evidence, graph and AI explanation.
4. Enter your name and a comment → **Approve** (recorded as a dry run) or **Reject**.
5. **Reveal injected fault** to check the answer; **Evaluation** shows the overall results.

### Useful commands

| Purpose | Command |
|---|---|
| Re-run evaluations and the report only | `.venv/Scripts/python -m aiops.build_all eval report` |
| Run system tests | `.venv/Scripts/python -m pytest tests -q` |
| Use Claude for explanations | set `ANTHROPIC_API_KEY` before starting (paid API) |
| Use MySQL | set `DATABASE_URL=mysql+pymysql://user:pass@host:3306/aiops` |
| Dashboard with hot reload | `npm --prefix dashboard run dev` (port 5173) |

---

## 7. Key decisions and issues fixed

| Area | Decision / fix | Why |
|---|---|---|
| Data source | Replay recorded RCAEval cases instead of a live Kubernetes stack | Reproducible, labelled, comparable with published results, runs on a laptop |
| Leakage | Labels only in evaluation/training code; past incidents from train cases only; tests enforce both | Honest numbers |
| Logs | Status-code-aware error flag; PII redaction; improved masking | Bare "503" matched latencies like `6.503 ms`; Sock Shop had 2.8 M distinct messages before masking |
| Detection | Only z-score + Isolation Forest open incidents (chosen on validation) | Union of all detectors produced false alarms in 31% of cases |
| Dedup | Fingerprint includes the detector | Otherwise a trigger alert could be hidden inside another detector's alert |
| Onset estimate | Back-dated by detector persistence; weak (info) blips ignored | Early/late anomaly time weakens RCA |
| Grounding | Retrieved documents count as a legitimate source | Template explanations cite similar past incidents |
| Live mode | Complete buckets only; 60 s diagnosis delay; background model warm-up | No look-ahead; accuracy does not improve after 60 s; first session no longer waits |
| Environment | scikit-learn pinned to 1.6.1; pure-Python SQLAlchemy; venv reuses system pyarrow | Windows Application Control blocks some compiled libraries (policy left untouched) |

---

## 8. Testing and verification

| Suite | Count | Covers |
|---|---|---|
| System tests (`tests/`) | 21/21 | Contracts, harmonisation, detection logic, correlation, safety gate, grounding, log detector, RCA rankers, no label leakage, end-to-end API (replay → RCA → approve, 409 on double decision), live window causality, **live = batch** consistency, full live API session |
| Pipeline tests (`dataset_pipeline/tests/`) | 27/27 | Schemas, timestamps, case ids, no leakage, splits, log templates, PII redaction |
| Dataset validation | 16/16 | Duplicates, ranges, NaN/inf, unknown services, label consistency, split isolation |
| Browser checks | ✓ | Batch replay, approval flow, live sessions on Online Boutique and Train Ticket test cases (correct root cause each time) |

---

## 9. Limitations and remaining work

| Item | Notes |
|---|---|
| Real cluster (live option 2) | Needs Docker + a demo app + Prometheus/Loki/Jaeger; only `PrometheusFeed.snapshot()` must be implemented |
| LLM explanations | No API key on this machine, so all results use the template explainer. Set `ANTHROPIC_API_KEY` and re-run the agent evaluation |
| MySQL | Not installed; SQLite used. `docker-compose.yml` provided |
| Log detector | Weak as a trigger (balanced accuracy 0.57); used as evidence only. A sequence model over templates is a natural next step |
| RE3 data | Undocumented fault codes (evaluated on root service only); fewest test cases; weakest live accuracy (57–67%) |
| Confidence values | Softmax scores, not calibrated probabilities |
| Report file | `dataset_pipeline/reports/load_traces_summary.json` lists only RE2-OB; re-run `load_traces.py` for the other sources to restore it |
| Version control | The folder is not a git repository yet |

---

## 10. Team module mapping

| Member | Module | Main code |
|---|---|---|
| Mansi Bagal | Anomaly detection | `aiops/detection/`, `aiops/eval/detection_eval.py` |
| Pranav Raikar | Root cause analysis & topology | `aiops/rca/`, `aiops/topology/`, `aiops/correlation/`, `aiops/eval/rca_eval.py` |
| Krishna Singh | Agent, knowledge base, backend, dashboard | `aiops/agent/`, `aiops/knowledge/`, `aiops/api/`, `aiops/db/`, `dashboard/` |
| Shared | Data pipeline, live mode, evaluation | `dataset_pipeline/`, `aiops/data/`, `aiops/live/`, `aiops/eval/` |

---

## 11. Where things are

| Path | Contents |
|---|---|
| `dataset_pipeline/` | Data pipeline, configs (incl. `config/topology/`), reports, tests |
| `aiops/` | The system: `data`, `detection`, `correlation`, `topology`, `rca`, `knowledge`, `agent`, `live`, `db`, `service`, `api`, `eval`, `build_all.py` |
| `dashboard/` | React + TypeScript app (built into `dashboard/dist`, served by the API) |
| `artifacts/` | Generated: case store, trained models, knowledge index, evaluation JSON, SQLite database |
| `tests/` | System tests |
| [README.md](README.md) · [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) · [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) | Setup · task tracker and log · all results |
