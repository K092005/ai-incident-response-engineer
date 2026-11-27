# AI Incident Response Engineer — Project Status & Implementation Plan

> **Historical (status review and plan written before implementation).** The current description is [PROJECT.md](PROJECT.md); progress is in [IMPLEMENTATION.md](IMPLEMENTATION.md).

*An Agentic AIOps System for Anomaly Detection and Root Cause Analysis in Microservices*

| | |
|---|---|
| Report date | 9 October 2026 |
| Team | Mansi Bagal (Anomaly Detection) · Pranav Raikar (RCA Agent) · Krishna Singh (Agentic Orchestration, LLM, Dashboard) |
| Guide | Pranali Kosamkar |
| Scope of this review | Everything in `D:\Download\Capstone` — planning documents, literature survey, synthetic dataset, the `dataset_pipeline` code, its outputs, reports and tests |

---

> **Update, later on 9 Oct 2026: the system described in §3–§7 has now been implemented.**
> Everything this report lists as "not started" (detection, correlation, RCA, fault classification, RAG knowledge
> base, LangGraph agent, approval workflow, FastAPI + database, React dashboard, evaluation) is built, tested and
> evaluated on the held-out test split. The data issues D1–D8 in §2 are fixed (D9/D10 left to you). See
> [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) for the task-by-task log, [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md)
> for the numbers, and [README.md](README.md) for how to run it. The sections below are kept as the original
> pre-implementation review and design rationale.
>
> **Update, 14 Oct 2026: live mode added** (§3.2's "offline replay first, live stack optional"). Recorded cases now stream in
> 20 s windows through the whole pipeline with a live dashboard view. A `PrometheusFeed` hook defines exactly what a real
> cluster must provide; the Docker-based live stack itself remains future work (Docker is not installed here).

## 0. Executive Summary

**Where the project stands:** the **planning, research and data layers are done and in good shape.** **None of the system itself has been built yet**: no anomaly detection, correlation, RCA, RAG, agent, API, database or dashboard code exists.

| Area | Status | Notes |
|---|---|---|
| Problem definition, objectives, architecture spec | ✅ Done | Synopsis (Level 2), Complete Project Analysis, Technical Onboarding & Architecture spec, Viva guide |
| Literature survey & research gaps | ✅ Done | ~25 papers, gap table, Excel literature matrix |
| Synthetic prototype dataset | ✅ Done | `LS/DATA` (60 cases, 6 services); useful for unit tests and demos only |
| **Real dataset pipeline (RCAEval RE1/RE2/RE3)** | ✅ **~95% done** | 736 labelled fault-injection cases, 3 apps, unified CSVs, train/val/test splits, 22/23 tests passing |
| Data pipeline fixes | ⚠️ Small fixes left | 1 failing check (stale RE2-OB traces), noisy log-error flag, no log templates (Drain3), no Sock Shop topology, PII in logs |
| Anomaly detection module | ❌ Not started | |
| Incident correlation | ❌ Not started | |
| Root cause analysis (graph + ranking) | ❌ Not started | Dependency graphs for OB and TT are already built |
| Fault-type classification (to choose a runbook) | ❌ Not started | |
| RAG knowledge base (runbooks + past incidents, FAISS) | ❌ Not started | **No runbooks have been written yet** |
| LangGraph AI investigation agent | ❌ Not started | |
| Human approval workflow | ❌ Not started | |
| FastAPI backend + MySQL | ❌ Not started | |
| React + TypeScript dashboard | ❌ Not started | |
| Evaluation framework & experiments | ❌ Not started | Labels and splits are ready, so this can begin as soon as one model exists |
| Mid-term presentation | ❌ Not started | `BTech-Midterm_Template_2026 (1).pptx` is still the blank template |

**Rough completion:** about **25–30%** of the total effort. Data engineering is usually the riskiest part of an AIOps project, and it is mostly behind you. What remains is the ML, the RCA, the agent, the application and the evaluation.

---

## 1. What Exists Today — Detailed Inventory

### 1.1 Documentation and research (root folder and `LS/`)

| File | What it contains | Usefulness going forward |
|---|---|---|
| `capstone_sy2 (2)-1.pdf` | Level-2 synopsis: abstract, 4 team objectives, individual module ownership, hardware/software requirements | The official scope. Final deliverables must map back to its 4 objectives |
| `AI_Incident_Response_Engineer_Technical_Onboarding_and_Architecture.docx` | MAPE-K architecture, module boundaries, **JSON contracts** (AnomalyPayload, RCAResultPayload, RemediationExecutionPayload), RCA scoring formula, LangGraph state, safety rules, edge cases, API endpoints, 2-week sprint plan | **The most important design doc.** The build plan in §5 follows it |
| `AI_Incident_Response_Engineer_Complete_Project_Analysis.docx` | Scope, who the user is (SRE/on-call), what is and isn't in the project | Use for the problem statement and use-case slides |
| `AI_Incident_Response_Engineer_Project_Pitch_and_Viva_Guide.docx` | Pitch and viva Q&A | Viva prep |
| `AI_Incident_Response_Engineer_Research_Papers_IEEE.docx`, `Anomaly_Detection_RCA_IEEE_Papers_and_Research_Gaps.docx`, `LS/*Paper_Links*.docx`, `LS/Anomoly Detection and Root Cause LS.docx`, `LS/Literature_Survey_Original_With_Algorithm_Limitations.xlsx`, `LS/*.pdf` | Literature survey: anomaly detection papers (trace-based, spatio-temporal, graph attention AE, MicroOps) and RCA papers (MicroRCA-style graph RCA, PatternMatcher, AlertRCA, MicroNet, causal inference, PinSQL, COCA), with a gap for each | Done. Mid-term needs ≥5 papers in tabular form, which is already covered |
| `LS/Complete_Project_Explanation.docx`, `LS/DataSet 1.docx` | Dataset rationale and the canonical 6-table schema (metrics/logs/traces/edges/features/labels) | The pipeline implements this schema |
| `BTech-Midterm_Template_2026 (1).pptx` | Department mid-term template (title, lit survey, problem statement, requirements, timeline, system and module UML, future plan, publication) | **Not filled in yet** |

### 1.2 Synthetic dataset (`LS/DATA`, `LS/generate_dataset.js`)

- A seeded, reproducible generator for a toy 6-service system (`frontend → api_gateway → order → {payment, inventory} → database`).
- 60 cases and 7 fault types (CPU, memory, DB failure, network delay, crash, bad deploy, config error), with downstream propagation lag.
- **Role now:** a small, clean fixture for **unit tests and the demo**, where propagation is textbook-clear. It should **not** be used for reported results, because it is synthetic and the generator encodes the answer.

### 1.3 Real data pipeline (`dataset_pipeline/`): the main completed work

**Source:** the **RCAEval benchmark**, 9 archives (RE1/RE2/RE3 × Online Boutique / Sock Shop / Train Ticket). Each trial is a real fault injected into a known service at a known timestamp, so ground truth comes for free.

**Code (`src/`, 15 scripts, run with `python run_pipeline.py`):** archive inspection, schema normalisation, streaming loaders for metrics/logs/traces that read directly from the zips, label preparation, 1-minute multimodal feature building, combination, dependency-graph construction, stratified case-level splits, and automated validation.

**Outputs:**

| File (`data/combined/`) | Size | Grain | Use |
|---|---|---|---|
| `combined_metrics.csv` | 253 MB, 2.29 M rows | case × 1-min × service × metric (long format) | Anomaly detection |
| `combined_logs.csv` | 378 MB, 846 k rows | one row per *anomalous* log line | Log evidence, log anomaly detection |
| `combined_traces.csv` | 116 MB | sampled spans (all error spans plus a capped sample of normal ones) | Trace evidence |
| `combined_dependency_edges.csv` | 35 MB | case × 1-min × caller→callee | Service graph and edge weights |
| `combined_multimodal_features.csv` | 107 MB, 513 k rows | case × 1-min × service | **Main model input**; contains no label columns |
| `combined_labels.csv` / `combined_evaluation_labels.csv` | 736 rows | one row per case | **Ground truth only**: `root_cause_service`, `fault_type`, `fault_start_time` |
| `data/evaluation/{train,val,test}_cases.csv` | 440 / 146 / 150 cases | case lists | Leak-free, case-level, stratified split |

Also produced: `reports/dependency_graph_online-boutique.{json,graphml}` and `reports/dependency_graph_train-ticket.{json,graphml}`, data-quality and combination reports, and per-stage summaries.

**Dataset characteristics that shape the design:**

| Source | Cases | Metrics | Logs | Traces | Fault types |
|---|---|---|---|---|---|
| RE1-OB / SS / TT | 125 each | ✅ | ❌ | ❌ | cpu, mem, disk, delay, loss |
| RE2-OB | 91 | ✅ | ✅ | ✅ | + socket |
| RE2-SS | 90 | ✅ | ✅ | ❌ | + socket |
| RE2-TT | 90 | ✅ | ✅ | ✅ | + socket |
| RE3-OB / TT | 30 each | ✅ | ✅ | ✅ | f1–f5 (undocumented codes) |
| RE3-SS | 30 | ✅ | ✅ | ❌ (files empty) | f1–f5 |

- Each case covers about **13–30 minutes**. The median pre-fault period is about 6.5–8 min for RE1 and about 12.5 min for RE2/RE3. At 1-minute resolution, that leaves only **~6–15 normal points per case**. This matters for detection (see §5.2).
- Metric names differ by generation: RE1 uses `latency`/`load`/`error`, while RE2/RE3 use `latency-50`/`latency-90`/`workload`/`diskio`/`socket`. A **harmonised feature set** is required.
- Feature rows include **15,383 rows of non-service pseudo-nodes** (`PassthroughCluster`, `main`, `loadgenerator`, …). These must be excluded from RCA candidates.

**Quality:** 15/16 validation checks pass and 22/23 pytest tests pass. Ground-truth leakage checks, split isolation and case-ID consistency all pass.

### 1.4 What is not present anywhere

There is no backend, no ML model, no RCA algorithm, no agent, no knowledge base or runbooks, no database schema, no frontend, no Docker setup, no evaluation scripts, and the project is not a git repository.

---

## 2. Gaps and Issues Found in the Completed Work (fix these first)

| # | Issue | Evidence | Fix | Effort |
|---|---|---|---|---|
| D1 | **Failing validation and test:** `dependency_edge_services_known` (13,426 bad edges) | All bad rows are `RE2-OB` with service name `frontendservice`. The alias `frontendservice → frontend` **is** in `load_traces.py` and `schema_mappings.yaml`, so the RE2-OB processed output is **stale**, generated before the alias was added. The OB dependency graph currently has both `frontend` and `frontendservice` nodes | `cd src && python load_traces.py RE2-OB && python build_features.py RE2-OB && python combine_datasets.py && python build_dependency_graph.py && python validate_outputs.py && pytest ../tests` | 30 min |
| D2 | **Log "error" flag has false positives** | The keyword `\b503\b` matches `GET /catalogue 200 6.503 ms`. `\b504\b` matches a CVV `"credit_card_cvv":504` in normal PaymentService logs. RE2-SS keeps **523 k** "anomalous" rows; the top message is `UnknownHostException: zipkin` (4,860×), which is constant background noise in every case | Match status codes only in a status context (`status[=: ]5\d\d`, `HTTP/\d\.\d" 5\d\d`, `statusCode":5\d\d`), not bare numbers. Then let the log anomaly model (§5.2) decide what is abnormal **relative to the pre-fault baseline**, instead of treating keyword hits as anomalies | 2–3 h |
| D3 | **No log templates** | `log_template` is filled for only ~6 k of 846 k rows (where RE2 `cluster_info.json` provided them). Drain3 is in the planned stack but unused | Add `src/parse_log_templates.py` using Drain3 per application, trained on train-split cases. Write `event_id` and `log_template` | 1 day |
| D4 | **No Sock Shop dependency graph** | RE2-SS has no traces and RE3-SS traces are empty, so no `dependency_graph_sock-shop` file exists | Hand-write `config/topology/sock-shop.yaml` from Sock Shop's published architecture (front-end → catalogue/carts/orders/user; orders → payment/shipping/carts/user; shipping → rabbitmq → queue-master; each service → its `-db`). Mark it `source: configured` (vs `observed`) so the report stays honest | 2 h |
| D5 | **Partial topology coverage** | The TT graph has 27 of 68 services; the OB graph has 8 of 11 (no `redis`, `adservice` edges, etc.) | RCA must treat every service with metrics as a candidate and use the graph only as a *boost* or propagation prior. Optionally merge the configured TT/OB topologies from the apps' repos | 2–4 h |
| D6 | **PII in logs** | 135 log lines contain demo `credit_card_number` values (Online Boutique's payment service) | Redact card numbers and CVVs at load time, or at least before any text goes into the LLM or vector index | 1 h |
| D7 | **Metric name harmonisation** | `latency` vs `latency-50/90`, `load` vs `workload` | Add a mapping layer: `latency_p50`, `latency_p90`, `throughput`, `error_rate`, `cpu`, `mem`, `disk_io`, `sockets`, with NaN where a metric isn't available | 2 h |
| D8 | README inaccuracy | It says raw logs are "left untouched inside data/raw/", but `data/raw/` is empty by design (data is read from the zips) | Edit the wording | 5 min |
| D9 | Disk usage, 28 GB | `RE2-OB/` (8.1 GB) is an extracted copy of `RE2-OB.zip`, and the pipeline reads from zips. `data/processed/` is 14 GB | After D1, consider deleting the extracted `RE2-OB/` folder (check that nothing references it first) | — |
| D10 | Not under version control | No `.git` | `git init`, add a `.gitignore` for `data/`, `*.zip`, `RE*/`, and push the code to a private GitHub repo shared by the team | 15 min |

---

## 3. Target System: What "Done" Looks Like

When the system replays a test case (an incident), the dashboard should show everything in the project brief's §7:

1. Detected anomaly and **severity**
2. **Affected services**
3. **Top-k root-cause candidates** with scores
4. Supporting **metric, log and trace evidence** (charts, log lines, slow/error spans)
5. **AI-generated explanation**, grounded in that evidence
6. **Retrieved runbook** and **recommended action**
7. **Human approval status** (Pending → Approved/Rejected, with comment)

The headline numbers come from running the whole pipeline over the **150 held-out test cases** (§6).

### 3.1 Architecture

```
          RCAEval cases (CSV)                        (optional) live stack
   combined_*.csv  +  test_cases.csv           OTel demo / Sock Shop + Prometheus
                 │                                          │
                 ▼                                          ▼
     ┌───────────────────────────────────────────────────────────────┐
     │  1. Telemetry Replay / Ingestion   (replays a case minute by   │
     │     minute as if live; never reads labels)                     │
     └──────────────────────────────┬────────────────────────────────┘
                                    ▼
     ┌───────────────────────────────────────────────────────────────┐
     │  2. Anomaly Detection   [Mansi]                                │
     │     metrics: robust z-score → Isolation Forest → LSTM-AE (PyTorch)
     │     logs: Drain3 template novelty / frequency shift            │
     │     traces: per-edge latency & error-rate shift                │
     │     → AnomalyEvent{service, signal, score, severity, time}     │
     └──────────────────────────────┬────────────────────────────────┘
                                    ▼
     ┌───────────────────────────────────────────────────────────────┐
     │  3. Incident Correlation   (dedup + time window + graph hops)  │
     │     → Incident{id, start, affected_services, events[]}         │
     └──────────────────────────────┬────────────────────────────────┘
                                    ▼
     ┌───────────────────────────────────────────────────────────────┐
     │  4. Root Cause Analysis   [Pranav]                             │
     │     NetworkX graph (observed + configured topology)            │
     │     scorers: evidence-weighted score, personalised PageRank /  │
     │     random walk, temporal precedence                           │
     │     + fault-type classifier on the top candidate               │
     │     → RCAResult{ranked candidates, evidence, causal_path}      │
     └──────────────────────────────┬────────────────────────────────┘
                                    ▼
     ┌───────────────────────────────────────────────────────────────┐
     │  5. AI Investigation Agent (LangGraph)   [Krishna]             │
     │     validate → summarise evidence → retrieve (FAISS) →         │
     │     reason (LLM) → plan action → safety check → await approval │
     │     → Recommendation{explanation, runbook, action, risk}       │
     └──────────────────────────────┬────────────────────────────────┘
                                    ▼
          FastAPI  ⇄  MySQL (incidents, evidence, RCA, approvals, audit)
                                    ▼
          React + TypeScript dashboard  →  Engineer approves / rejects
                                    ▼
          Feedback → stored → new "historical incident" in the knowledge base
```

### 3.2 Decision: offline replay first, live stack optional

The architecture document describes a live Prometheus/ELK/Jaeger stack with a fault injector. The project overview instead names three consolidated CSVs as the data source. **Recommendation:** build the **CSV replay** path as the primary system. It is reproducible, labelled, comparable with published RCAEval baselines, and runs on one laptop. Present the live stack as an **optional extension** in the final phase, if time permits. A small Docker Compose demo of Online Boutique or Sock Shop with a `stress-ng` CPU fault, pushed through the same pipeline, would be enough. The replay module's interface (a stream of per-minute telemetry windows) is the seam where a live Prometheus adapter can be plugged in later without changing anything downstream.

### 3.3 Tech-stack inconsistencies to resolve

The documents disagree in a few places. Pick one option for each and update the synopsis or slides so the panel sees a consistent story:

| Concern | Project overview (newest) | Synopsis / Architecture doc | Recommendation |
|---|---|---|---|
| Relational DB | MySQL | PostgreSQL 15 | **MySQL** (as in the overview). Either works; just be consistent |
| Vector store | FAISS + embeddings | ChromaDB | **FAISS**, because the KB is small (<1,000 docs) and it needs no server |
| ML | PyTorch | scikit-learn (Isolation Forest), optional LSTM-AE | **Both**: scikit-learn for baselines, PyTorch for the deep model |
| Observability | CSV dataset | Prometheus, Grafana, ELK, Jaeger | CSV replay is primary; the live stack is optional (§3.2) |
| Remediation | Recommend + human approves | Allowlisted executor with dry run | **Recommend + approve + dry-run "execute" log only**; no real execution against infrastructure |
| Frontend | React + TypeScript | not specified | React + TS (Vite) |

---

## 4. Proposed Repository Layout

```
Capstone/
├── dataset_pipeline/                 # ✅ exists
├── aiops/                            # NEW – the system (Python 3.11 package)
│   ├── contracts/                    # Pydantic models shared by all modules
│   │   ├── anomaly.py                #   AnomalyEvent
│   │   ├── incident.py               #   Incident
│   │   ├── rca.py                    #   RCACandidate, RCAResult, Evidence
│   │   └── recommendation.py         #   Recommendation, ApprovalDecision
│   ├── data/                         # case loader, feature harmonisation, replay stream
│   ├── detection/                    # [Mansi]
│   │   ├── metric_detectors.py       #   zscore / MAD, IsolationForest, LSTM-AE
│   │   ├── log_detector.py           #   Drain3 template novelty & frequency
│   │   ├── trace_detector.py         #   edge latency / error shifts
│   │   └── severity.py
│   ├── correlation/                  # dedup + grouping into incidents
│   ├── rca/                          # [Pranav]
│   │   ├── graph.py                  #   load observed + configured topology (NetworkX)
│   │   ├── scorers/                  #   evidence_score.py, pagerank.py, baro_like.py
│   │   ├── fault_classifier.py       #   cpu/mem/disk/delay/loss/socket
│   │   └── explain.py                #   causal path + evidence bundle
│   ├── knowledge/                    # [Krishna]
│   │   ├── runbooks/*.md             #   hand-written runbooks
│   │   ├── build_history.py          #   past-incident docs from TRAIN cases only
│   │   └── index.py                  #   embeddings + FAISS
│   ├── agent/                        # [Krishna] LangGraph graph, nodes, prompts, LLM client
│   ├── api/                          # FastAPI app, routers
│   ├── db/                           # SQLAlchemy models, Alembic migrations
│   └── eval/                         # detection_eval.py, rca_eval.py, agent_eval.py
├── dashboard/                        # NEW – React + TypeScript (Vite)
├── tests/                            # unit tests on LS/DATA fixtures + integration tests
├── docker-compose.yml                # mysql + api + dashboard
└── README.md
```

---

## 5. How to Build Each Module

### 5.1 Data access and replay layer (shared, about 2 days, build first)

- `load_case(combined_case_id)` returns the feature frame, logs, spans, edges and the application name. It **must not return labels**; labels are only read by `aiops/eval/`.
- **Harmonise features** (issue D7) into a fixed list per service: `cpu, mem, latency_p50, latency_p90, throughput, error_rate, disk_io, sockets, log_count, log_error_count, trace_req, trace_err, trace_lat_mean`.
- **Two resolutions.** The 1-minute features in `combined_*` give only ~6–15 normal points per case, which is too few for a statistical baseline. For **detection**, load the full-resolution per-source `data/processed/<SOURCE>/metrics.csv` (per-second) and resample to **10–15 s**. Keep 1-minute data for **RCA features and the dashboard**.
- `ReplayStream(case_id, step="15s")` yields windows in time order. The dashboard can "play" an incident from it.
- Drop pseudo-nodes (`PassthroughCluster`, `main`, `frontend-external`, `loadgenerator`, `istio-init`) from candidate lists.

### 5.2 Module 1: Anomaly detection (Mansi)

**Goal:** for each case, emit `AnomalyEvent`s *after* the fault starts and few or none before it.

**Approach, in increasing complexity (each step is a baseline for the next):**

1. **Statistical baseline.** For each service and metric, compute a robust z-score `(x − median)/(1.4826·MAD)` against a reference window. That window is the first *N* minutes of the case (e.g. the first 4 min), or a rolling past window. Flag when |z| > k for m consecutive points. This uses no labels and works on all 736 cases.
2. **Isolation Forest** (scikit-learn), per application, on per-service feature vectors normalised against the reference window. Train it on **normal-period windows of train-split cases** (the time before `fault_start_time`; using labels from *train* cases for this is legitimate). Tune the contamination and threshold on **val**.
3. **Deep model (PyTorch): LSTM autoencoder or USAD** on multivariate service windows (e.g. 20 × 15 s). The reconstruction error is the anomaly score. Train it on normal windows only. This is the "PyTorch" component of the stack.
4. **Log anomalies:** use Drain3 templates (D3). For each service and window, flag (a) templates never seen in the reference window, (b) template-frequency shifts (Poisson or chi-square against the baseline), and (c) error-template bursts. Because this compares against the baseline, constant noise such as `UnknownHostException: zipkin` will no longer fire.
5. **Trace anomalies:** per caller→callee edge, flag p90 latency or error-rate shifts against the reference window.

**Severity:** `critical` if (score high **and** a user-facing service such as `frontend`, `front-end` or `ts-ui-dashboard` is affected) or error_rate jumps above X%; `warning` if the score is high; `info` otherwise. Make it a small documented rule table.

**Output:** a `AnomalyEvent` with `service, signal_type (metric|log|trace), metric_name, observed, baseline, score∈[0,1], severity, timestamp, fingerprint`.

**Evaluation (on test cases):**
- **Case detection rate (recall):** the fraction of cases with ≥1 alert in `[fault_start, fault_start + 5 min]`
- **Detection delay:** first alert time minus `fault_start_time`, as a median
- **False alarms:** alerts per hour in the pre-fault period (precision proxy)
- Window-level precision/recall/F1 with "post-fault = anomalous". State clearly that this is approximate, because not every service is affected.
- Report the results by source and by modality set (metrics-only vs metrics + logs + traces). This is how you **show what multimodality contributes**.

### 5.3 Incident correlation

- **Dedup:** collapse events with the same `fingerprint = service:signal:metric` inside a 2–5 min window.
- **Grouping:** merge events into one incident when they are within Δt (e.g. 5 min) **and** within ≤2 hops in the dependency graph, or when the graph is unknown.
- **Incident fields:** `incident_id, start_time, affected_services, n_raw_alerts, n_events_after_dedup, max_severity`.
- **Metric:** **alert compression ratio** (`raw alerts / incidents`). This directly demonstrates "group related alerts" from the brief. In replay, each case should ideally produce exactly 1 incident.

### 5.4 Module 2: Root cause analysis (Pranav)

**Input:** an Incident plus that case's features, logs, spans and edges. **Output:** a ranked list of services with scores, a causal path and an evidence bundle.

**Graph:** `rca/graph.py` builds a `networkx.DiGraph` per application. It uses **observed edges** (from `reports/dependency_graph_*.json` and the case's own `combined_dependency_edges` rows, weighted by request count and error rate) **plus configured edges** (the Sock Shop YAML from D4, and optionally missing OB/TT edges). Nodes carry attributes such as anomaly score, first-anomaly time and evidence.

**Scorers.** Implement 3 and compare them; that comparison is your RCA experiment.

1. **Baseline: "most anomalous service"** (max metric z-score after the fault) and **N-sigma** / **BARO-style** (rank services by the largest robust-z shift of any metric). These are simple but strong on RCAEval and are the baselines you must beat or match.
2. **Graph random walk (MicroRCA-style):** personalised PageRank over the call graph, walking in the caller → callee direction, which is *against* the direction faults propagate. Add weak backward edges and self-loops so the walker cannot get stuck. The personalisation vector is each service's anomaly score, and edges are weighted by the correlation between caller latency and callee metrics. Walk mass accumulates at the service whose fault explains the symptoms seen in its callers.
3. **Evidence-weighted score** (the formula from the architecture doc), which is interpretable and gives you the explanation for free:
   ```
   score(c) = w1·anomaly_severity(c)        # how abnormal c itself is
            + w2·temporal_precedence(c)     # c went anomalous before its callers
            + w3·downstream_coverage(c)     # fraction of anomalous services reachable from c
            + w4·dependency_consistency(c)  # anomalies follow c's call paths
            + w5·cross_signal_evidence(c)   # metric + log + trace agree on c
            − w6·contradiction_penalty(c)   # c is a pure victim (only latency, no own-resource issue)
   ```
   Fit the weights `w1..w6` on the **train** split (grid search or logistic regression on "is root cause") and select on **val**. Never fit them on **test**.

**Fault-type classifier:** a small gradient-boosted tree or logistic regression over the top candidate's *metric deltas* (Δcpu, Δmem, Δdisk_io, Δlatency, Δerror, Δsockets, log-template types). It predicts `cpu | mem | disk | delay | loss | socket`. Train it on RE1/RE2 train cases; RE3 codes are undocumented, so exclude RE3. The predicted fault type is what lets the agent pick the right runbook.

**Graceful degradation**, as required by the architecture doc's edge-case table:
- No traces (RE1, all SS) → configured topology plus metrics only; mark `evidence_limitations=["no_traces"]`.
- No logs (RE1) → skip log evidence.
- Low top score or a small gap between #1 and #2 → `status="insufficient_evidence"` or "ambiguous", and return the top 3.

**Evaluation:** **AC@1, AC@3, Avg@5, MRR** against `root_cause_service` on the 150 test cases, reported per source, per app and per fault type (RE1/RE2 only for fault type). Also report fault-type classification accuracy and a confusion matrix. Because the data is RCAEval, you can **compare against the baselines published in the RCAEval paper** (BARO, CIRCA, RCD, MicroCause, etc.) on the same subsets. Cite their numbers; don't re-run them unless you have time.

### 5.5 Knowledge base and RAG (Krishna)

Nothing exists here yet, so this needs authoring:

1. **Runbooks (hand-written, about 10 Markdown files)**, one per failure mode. Each has a fixed structure (Symptoms / Likely causes / Diagnostics / Remediation steps / Risk / Rollback):
   `cpu-saturation.md`, `memory-leak-oom.md`, `disk-io-stress.md`, `network-delay.md`, `packet-loss.md`, `socket-exhaustion.md`, `database-slowdown.md`, `pod-crash-restart-loop.md`, `downstream-dependency-timeout.md`, `generic-unknown-fault.md`. Add front-matter metadata (`fault_type`, `applies_to`, `risk_level`, `action_ids`).
2. **Service notes:** one short doc per application (its services, the critical path, which are DBs). These help the LLM reason about Train Ticket's 68 services.
3. **Historical incidents:** `build_history.py` turns each **train-split case** into a short post-mortem ("adservice CPU saturation in online-boutique; symptoms: frontend p90 latency ↑, adservice cpu 95%; root cause: adservice; fix: scale/limit CPU"). **Never generate these from val or test cases**, or retrieval would leak the answer.
4. **Index:** chunk (~300–500 tokens) → embed with a sentence-transformers model (e.g. `all-MiniLM-L6-v2` or `bge-small-en`) → **FAISS** `IndexFlatIP`. Store the metadata in a side JSON file. Retrieve with a metadata filter (application, predicted fault type) plus a semantic query built from the evidence summary.
5. **Evaluation:** **Runbook hit@k**, whether the runbook for the true fault type is in the top-k retrieved (RE1/RE2), and **similar-incident hit**, whether a retrieved past incident has the same root-cause service or fault type.

### 5.6 AI investigation agent: LangGraph (Krishna)

**State** (adapted from the architecture doc):
```python
class IncidentState(TypedDict):
    incident_id: str
    incident: Incident
    rca_result: RCAResult
    evidence_summary: str
    retrieved_docs: list[RetrievedDoc]
    explanation: str
    recommendation: Recommendation   # action_id, target, steps, risk_level, runbook_ref
    approval: Literal["pending", "approved", "rejected"]
    loop_count: int
    errors: list[str]
```

**Nodes:** `validate` → `summarize_evidence` (deterministic: top metrics deltas, 5 representative log lines, slowest/erroring spans, with **PII redacted**) → `retrieve_knowledge` (FAISS) → `reason` (LLM: explain why the top candidate is the cause, cite the evidence IDs, state uncertainty) → `plan_action` (LLM picks **one `action_id` from an allowlist** such as `restart_service`, `scale_out`, `raise_memory_limit`, `rollback_deploy`, `investigate_network`, or `manual_investigation`; no free-form commands) → `safety_check` (Pydantic validation, risk level, target exists) → `await_approval` (interrupt; LangGraph's human-in-the-loop `interrupt` / checkpointer) → `record_outcome`.

**Rules:**
- The LLM **does not detect anomalies or choose the root cause**. It explains and recommends, grounded in the deterministic RCA output. This matches the architecture doc's design philosophy, and it is the answer to the viva question "isn't the LLM just hallucinating?"
- **Fallback:** if the LLM is unavailable, produce a templated explanation from the RCA result plus the top runbook. The system must still work.
- Loop limits: `MAX_STEPS`, one retry per tool, and a circuit breaker.
- **LLM choice:** keep it model-agnostic behind LangChain's chat-model interface. A hosted API model (e.g. Claude or another provider) gives the best explanation quality; a local model through Ollama works offline. Document the model used in every experiment.

**Evaluation of the agent** (this is where LLM projects are usually weakest, so plan it):
- **Grounding check (automatic):** every service or metric named in the explanation must exist in the evidence bundle; report the % of explanations with zero ungrounded claims.
- **Action appropriateness (automatic, RE1/RE2):** whether the recommended `action_id` is in the set allowed for the true fault type.
- **Human rating:** each team member and the guide rate ~30 test incidents on a 1–5 rubric (correctness, clarity, usefulness).
- **Ablation:** RCA alone vs RCA + RAG vs RCA + RAG + LLM.

### 5.7 Backend API (FastAPI) and database (MySQL)

**Tables:**
`incidents` (id, case_id, application, start_time, severity, status, affected_services JSON) ·
`anomaly_events` · `rca_results` (incident_id, rank, service, score, reason_codes JSON) ·
`evidence` (incident_id, type, summary, ref) · `investigations` (explanation, retrieved_doc_ids, llm_model, prompt_hash) ·
`recommendations` (action_id, target, risk_level, steps, runbook_ref) ·
`approvals` (recommendation_id, decision, reviewer, comment, decided_at) · `audit_log`.

Use SQLAlchemy + Alembic, and run MySQL 8 in Docker Compose.

**Endpoints:**

| Method | Path | Purpose |
|---|---|---|
| GET | `/cases?split=test` | List replayable cases (no labels exposed) |
| POST | `/incidents/replay/{case_id}` | Run the full pipeline on a case; returns `incident_id` |
| GET | `/incidents`, `/incidents/{id}` | List and detail |
| GET | `/incidents/{id}/timeline` | Metric series + anomaly markers for charts |
| GET | `/incidents/{id}/rca` | Ranked candidates + causal path + graph |
| GET | `/incidents/{id}/evidence` | Logs, spans, metric deltas |
| GET | `/incidents/{id}/investigation` | Explanation, runbooks, recommendation |
| POST | `/recommendations/{id}/approve` · `/reject` | Human decision + comment |
| GET | `/eval/summary` | Precomputed evaluation metrics for the dashboard |

Run long pipelines as background tasks and have the UI poll (or use Server-Sent Events) for status `OPEN → INVESTIGATING → RCA_READY → AWAITING_APPROVAL → APPROVED/REJECTED`.

### 5.8 Dashboard (React + TypeScript)

Use Vite + React + TS, TanStack Query for data, Recharts or ECharts for time series, React Flow or Cytoscape.js for the service graph, and a simple component library (MUI or shadcn/ui).

**Pages:**
1. **Incidents list:** severity badge, app, start time, status, top root-cause candidate, approval state; a "Replay a test case" button.
2. **Incident detail** with tabs or sections:
   - Header: severity, affected services, status
   - **Timeline:** metric charts per affected service with anomaly markers and a vertical line at detection time
   - **Service graph:** nodes coloured by anomaly score, the root-cause candidate highlighted, the causal path drawn
   - **RCA ranking:** top-5 with score bars and reason codes
   - **Evidence:** log lines (templated, redacted), slow/error spans, metric deltas
   - **AI investigation:** explanation, retrieved runbook (expandable), recommended action with its risk badge
   - **Approval panel:** Approve / Reject + comment → status updates, audit trail
3. **Evaluation page:** AC@1/3, MRR, detection recall and delay, compression ratio, as charts by source. This makes the results demo-able.

---

## 6. Evaluation Plan (the experiments the report and paper will contain)

| Question | Metric(s) | Data |
|---|---|---|
| Does detection catch injected faults quickly with few false alarms? | Case recall, median detection delay, false alarms/hour, window F1 | Test split, all 9 sources |
| Does multimodality help detection and RCA? | Same metrics: metrics-only vs + logs vs + logs + traces | RE2-OB, RE2-TT, RE3-OB, RE3-TT (full modality) |
| Does alert correlation reduce noise? | Alert compression ratio, incidents per case | All test cases |
| How good is RCA? | AC@1, AC@3, Avg@5, MRR; compared with N-sigma/BARO-style baselines and published RCAEval baselines | Test split, per source/app |
| Does the graph help? | RCA with vs without the topology term | OB, TT |
| Can we name the fault type? | Accuracy, confusion matrix | RE1 + RE2 test |
| Is retrieval relevant? | Runbook hit@1/@3 | RE1 + RE2 test |
| Is the AI explanation trustworthy? | Grounding rate, action appropriateness, human 1–5 rating | ~30 test incidents |
| How long does triage take? | Wall-clock from incident creation to recommendation (p50/p95) | All test cases |

**Rules:** tune everything on **val**, report on **test** once, fix random seeds, and save configs and results as JSON in `aiops/eval/results/`. The project brief says effectiveness "will be measured through experiments", and this table is that measurement. Don't claim the synopsis's "30–40% MTTR reduction" unless you actually run a with/without user study. Report **triage latency** instead.

---

## 7. Phased Implementation Roadmap

The plan is laid out as **about 12 weeks**. Adjust it to the department's actual mid-term and final dates. Weeks 1–4 produce a **thin end-to-end vertical slice** (simple models everywhere, all wired together) before any model gets sophisticated. That ordering is the single biggest de-risking step.

| Phase | Weeks | Mansi (Detection) | Pranav (RCA) | Krishna (Agent / App) | Exit criterion |
|---|---|---|---|---|---|
| **0. Fix & set up** | 1 | D2 (log flag), D3 (Drain3), D6 (PII) | D1 (re-run RE2-OB), D4 (SS topology), D7 (harmonise) | Git repo, `contracts/`, FastAPI + MySQL skeleton in Docker Compose, React scaffold | Tests 23/23 green; contracts merged |
| **1. Vertical slice** | 2–4 | `data/` replay layer; robust z-score detector; severity; correlation/dedup | Graph loader; N-sigma/BARO-style baseline ranking; RCAResult + evidence bundle | ~10 runbooks; FAISS index; LangGraph with retrieval + LLM + template fallback; approval endpoints; incidents list + detail page (basic) | **Replay one test case end-to-end in the dashboard**; first AC@1/AC@3 numbers |
| **2. Mid-term** | 4–5 | Detection eval script + first numbers | RCA eval script + baseline numbers | Fill in `BTech-Midterm_Template` (lit survey ✓, problem, requirements, timeline, system and module UML, demo screenshots) | Mid-term presentation |
| **3. Strong models** | 5–8 | Isolation Forest; PyTorch LSTM-AE/USAD; log template-novelty detector; trace edge detector | PageRank/random walk; evidence-weighted scorer with weights learned on train; fault-type classifier | History-from-train builder; metadata filters; action allowlist + safety check; evidence/graph/timeline UI; approval panel + audit | All models evaluated on val |
| **4. Evaluation** | 9–10 | Ablations (modality, thresholds) | Ablations (graph vs no graph, scorer comparison), comparison with RCAEval-published baselines | Agent eval (grounding, action appropriateness, human rating), evaluation page in the dashboard | Final test-set numbers frozen |
| **5. Polish & write-up** | 11–12 | Optional: live demo with OTel demo / Sock Shop + `stress-ng` | Paper experiments section | Docker Compose one-command run, README, demo video | Final report, paper, demo |

**Critical path:** contracts → replay layer → baseline detector → baseline RCA → agent with fallback → dashboard. Everything sophisticated plugs into this chain later.

---

## 8. Immediate Next Steps (this week)

1. **Fix the stale RE2-OB output** (D1) and re-run validation and tests:
   ```bash
   cd dataset_pipeline/src
   python load_traces.py RE2-OB
   python build_features.py RE2-OB
   python combine_datasets.py
   python build_dependency_graph.py
   python validate_outputs.py
   pytest ../tests
   ```
   (`load_traces.py` and `build_features.py` both take source names as arguments; running them with no arguments reprocesses all 9 sources.)
2. **Version control:** `git init`, add a `.gitignore` (data, zips, extracted `RE*/` folders), and push to a private team repo.
3. **Freeze the contracts:** write `aiops/contracts/*.py` (Pydantic). This lets all three members work in parallel against mocks.
4. **Resolve the tech-stack decisions** in §3.3 with the team and guide (MySQL vs Postgres, FAISS vs Chroma, which LLM).
5. **Start the runbooks.** They are pure writing, unblock RAG, and nobody owns them yet.
6. **Build the baseline detector + baseline RCA** on 5 test cases and look at the results by eye before building anything clever.

---

## 9. Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Short pre-fault periods (~6–15 min) | Weak per-case baselines at 1-min resolution | Detect at 10–15 s from the per-second processed metrics; also train global normal models on train-split normal periods |
| Missing modalities (RE1, Sock Shop) | Multimodal RCA can't run everywhere | Explicit degradation paths; report results per modality subset |
| Partial or absent topology | Graph scorer misleads | Configured topology for SS; all metric services are candidates; graph term is a boost, not a gate |
| RE3 fault codes undocumented | Can't evaluate fault type on RE3 | Evaluate RE3 on root-cause service only (as the pipeline README already advises) |
| LLM hallucination or wrong advice | Credibility | LLM only explains deterministic RCA; allowlisted actions; grounding check; human approval |
| Data leakage into RAG or weight fitting | Inflated results | Build history only from train cases; tune on val; single test run; reuse `test_no_leakage.py` patterns |
| PII in logs reaching an external LLM | Privacy | Redact before summarising or indexing (D6) |
| Scope creep (live K8s stack, auto-remediation) | Unfinished core | Live stack and real execution are explicitly optional (phase 5) |
| Disk space (28 GB used) | Slow machine, failed runs | Remove the duplicate extracted RE2-OB folder after verification |

---

## 10. Mapping to the Synopsis Objectives

| Synopsis objective | Delivered by |
|---|---|
| 1. Monitoring and data processing system that collects logs, metrics and traces, preprocesses, extracts features, and identifies abnormal behaviour | `dataset_pipeline/` ✅ + `aiops/data` replay + `aiops/detection` |
| 2. Agentic AI framework coordinating specialised agents for analysis, evidence correlation, reasoning and recommendations | `aiops/correlation` + LangGraph agent (`aiops/agent`) |
| 3. Intelligent RCA agent using service dependencies, logs, metrics and traces to rank probable root causes | `aiops/rca` (graph + scorers + fault classifier) |
| 4. Interactive incident-response system with LLM reasoning, knowledge base, dashboard, engineer feedback and approval | `aiops/knowledge` + FastAPI + MySQL + React dashboard with approval panel |

**Key contribution (for the paper):** one reproducible pipeline that integrates multimodal telemetry, anomaly detection, alert correlation, graph-based RCA, RAG over runbooks and past incidents, and a grounded LLM investigation agent with human approval. It is evaluated end-to-end on a public labelled benchmark (RCAEval, 736 fault-injection cases across 3 microservice systems), with ablations showing what each component contributes.
