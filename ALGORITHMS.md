# Algorithms Used in the AI Incident Response Engineer

For every algorithm in the system, this document records **where** it is implemented, **what** it does, **why** it was chosen over the alternatives, **how** it works, the **settings** used and its **measured result**. All results are on the held-out **test split** (150 of the 736 RCAEval fault-injection cases), which was never used for training or tuning.

---

## Contents

1. [Overview: the pipeline](#1-overview-the-pipeline)
2. [Data preparation](#2-data-preparation)
3. [Anomaly detection](#3-anomaly-detection)
4. [Incident correlation](#4-incident-correlation)
5. [Root cause analysis](#5-root-cause-analysis)
6. [Knowledge retrieval (RAG)](#6-knowledge-retrieval-rag)
7. [Investigation agent](#7-investigation-agent)
8. [Live mode](#8-live-mode)
9. [Evaluation metrics](#9-evaluation-metrics)
10. [Summary table: algorithm → file → reason](#10-summary-table)
11. [Results at a glance](#11-results-at-a-glance)

---

## 1. Overview: the pipeline

The system watches a microservice application's **metrics, logs and traces**. It detects abnormal behaviour, groups related alerts into incidents, ranks the services most likely to have caused each incident, retrieves the relevant runbook and similar past incidents, and has an agent explain the cause and recommend one safe action. An engineer approves or rejects that action; nothing is executed automatically.

```
telemetry ─▶ 1 data prep ─▶ 2 detection ─▶ 3 correlation ─▶ 4 root cause ─▶ 5 retrieval ─▶ 6 agent ─▶ 7 human approval
```

| Stage | Question it answers | Main algorithms | Package |
|---|---|---|---|
| Data preparation | What happened, in one uniform format? | Resampling, masking, Drain3, PII redaction | `dataset_pipeline/`, `aiops/data/` |
| Detection | Is something abnormal right now? | Robust z-score, Isolation Forest, LSTM autoencoder, Poisson log test, trace-edge test | `aiops/detection/` |
| Correlation | Which alerts belong to the same problem? | Fingerprint dedup, union-find | `aiops/correlation/` |
| Root cause analysis | Which service caused it, and what kind of fault? | N-sigma, BARO, Personalised PageRank, learned evidence score, gradient-boosted trees | `aiops/rca/`, `aiops/topology/` |
| Retrieval | What do runbooks and past incidents say? | Sentence embeddings, FAISS, MMR | `aiops/knowledge/` |
| Agent | How do we explain it and what should we do? | LangGraph, LLM / template, safety gate, grounding check | `aiops/agent/` |
| Live mode | Can it all happen in real time? | Causal windows, replay clock, tick loop, SSE | `aiops/live/` |

**Design principles behind every choice**

- **Simple and explainable first.** Every learned model has a simpler baseline beside it, and both are measured.
- **Algorithms decide, the LLM explains.** The root cause comes from deterministic scoring. The language model only writes the explanation, and that explanation is checked against the evidence.
- **No leakage.** The ground truth (which service was faulted, and when) is never visible to detection, RCA or the agent. It is used only for training (train split), tuning (validation split) and scoring (test split).
- **Safe by construction.** Only fixed, allowlisted actions can be recommended, and approval records a dry run only.

---

## 2. Data preparation

The benchmark arrives as nine zip archives with different layouts, metric names and time units. This stage makes the data uniform, small and free of personal information.

### 2.1 Streaming archive reading and schema normalisation
- **Where:** `dataset_pipeline/src/common.py` (`SourceArchive`), `load_metrics.py`, `load_logs.py`, `load_traces.py`, `normalize_schemas.py`
- **What:** reads every trial straight from the zip files and converts it to one schema: Unix-second timestamps, a service column and a metric column.
- **Why:** the archives are about 5 GB compressed but about 40 GB extracted. Streaming avoids 40 GB of duplicate disk use, never modifies the originals and is faster. One canonical schema means every later algorithm is written once, not once per data source.
- **How:** log timestamps arrive in nanoseconds and trace timestamps in microseconds; both are converted to seconds. Every row carries `combined_case_id` = source + case + trial, so experiments can never be confused.

### 2.2 Count-weighted resampling
- **Where:** `dataset_pipeline/src/common.py` (1-minute), `aiops/data/build_case_store.py` (10-second)
- **What:** turns per-second metrics into 10-second buckets (for detection) and 1-minute buckets (for RCA features and charts).
- **Why:** per-second data is noisy and huge (more than 130 million rows). 10 s keeps enough points for fast detection (each case has only 6–15 minutes of normal data); 1 minute is enough to compare services. Weighting by sample count keeps the averages correct when partial buckets are merged.
- **How:** bucket = ⌊t / width⌋ × width. Keep (sum, count) per bucket, merge, then mean = sum / count.

### 2.3 Metric harmonisation
- **Where:** `aiops/data/harmonize.py`
- **What:** maps each benchmark generation's metric names onto 8 canonical metrics (`cpu, mem, latency_p50, latency_p90, throughput, error, disk_io, sockets`) and drops pseudo-nodes such as `PassthroughCluster`.
- **Why:** RE1 uses `latency` and `load`, while RE2/RE3 use `latency-50`, `latency-90` and `workload`. Without one vocabulary, a single model could not be trained across all three generations.

### 2.4 Regex error detection on logs
- **Where:** `dataset_pipeline/src/load_logs.py` → `classify()`; patterns in `dataset_pipeline/config/preprocessing.yaml`
- **What:** marks a log line as error, exception or timeout using its level column and word-boundary keyword patterns. HTTP 5xx codes only count in a status context (`statusCode":503`, `HTTP/1.1" 504`).
- **Why:** fast, transparent pre-filtering of millions of lines. The status-context rule fixed a real bug: a bare `503` matched latencies like `6.503 ms` and card CVVs like `"cvv":504`.

### 2.5 PII redaction
- **Where:** `dataset_pipeline/src/load_logs.py` → `redact()`
- **What:** replaces the card numbers and CVVs that the Online Boutique payment service logs with `[REDACTED]`.
- **Why:** payment data must never reach the dataset, the vector index or an LLM prompt, so it is removed at the earliest point (load time).

### 2.6 Variable masking
- **Where:** `dataset_pipeline/src/load_logs.py` → `mask_one()`
- **What:** replaces the changing parts of log messages (timestamps, UUIDs, IPs, hex IDs, numbers, `key=value` values, JSON string values) with placeholders such as `<NUM>` and `<*>`.
- **Why:** template mining only works if messages that mean the same thing look identical. Without masking, Sock Shop produced **2.8 million** "distinct" messages (every username and email differed); with it, **4,228**. The rules are idempotent, so they can be re-applied to already-masked text.
- **Settings:** Python `re` engine (pandas 3's Arrow/RE2 cannot do the look-arounds needed); messages truncated to 300 characters.

### 2.7 Drain3 log template mining
- **Where:** `dataset_pipeline/src/build_log_templates.py`
- **What:** groups masked messages into templates such as `Timeout calling <*> after <NUM> ms`, each with an event id, and produces per-minute counts per (service, template).
- **Why:** logs are free text, and detectors need countable events. Drain is the standard online log parser in AIOps research: fast, label-free and accurate. It was also part of the planned technology stack.
- **How:**
  1. Route each message through a fixed-depth tree, first by token count, then by its first tokens.
  2. In the leaf, join the most similar template if similarity ≥ threshold; differing tokens become `<*>`. Otherwise start a new template.
  3. Learn from the 150,000 most frequent messages per application; the rare tail is only *matched* against those templates, which bounds time and memory.
- **Settings:** similarity 0.4, depth 4, `MAX_LEARN` = 150,000.
- **Result:** 128 templates for Online Boutique, 455 for Sock Shop, 237 for Train Ticket.

### 2.8 Span parent → child resolution (dependency edges)
- **Where:** `dataset_pipeline/src/load_traces.py`
- **What:** finds each span's parent span's service; parent in A and child in B means "A calls B". Per minute it records request count, mean and max latency, and errors.
- **Why:** this produces the observed dependency graph that correlation (graph distance) and RCA (who calls whom) depend on. Edges come only from calls actually seen.

### 2.9 Stratified, case-level train/validation/test split
- **Where:** `dataset_pipeline/src/create_splits.py`
- **What:** splits the 736 cases 60/20/20 (440 / 146 / 150), stratified by (source, fault type), with a fixed seed.
- **Why:** splitting by *case*, not by row, means no part of a test experiment is ever seen in training. Stratification keeps every application and fault type in every split. The split is never regenerated, so results stay comparable.

---

## 3. Anomaly detection

Every detector compares each service with its **own first 4 minutes** (the warm-up window), because services differ by orders of magnitude and the three generations use different units. All detectors are **causal**: a decision at time *t* only uses data up to *t*. Five detectors were built, from simplest to most complex, so each can be measured against the others.

### 3.1 Robust z-score (median / MAD) with m-of-n persistence
- **Where:** `aiops/detection/base.py` (`robust_stats`, `zframe`, `episodes`), `aiops/detection/zscore.py`
- **What:** z = (x − warm-up median) / robust scale for every service and metric. An alert fires when |z| > k for m of the last n points.
- **Why:** it needs no training, works on all 736 cases including metrics-only ones, and is explainable ("CPU is 78× its normal variability"). The median and MAD are used instead of the mean and standard deviation because a single spike inflates the standard deviation and hides itself, while the median does not move. Persistence suppresses one-off blips.
- **How:**
  - scale = max(1.4826·MAD, 5 % of |median|, (q95 − q05)/3.29, per-metric floor). The extra floors stop flat or mostly-zero series such as disk I/O from producing huge z for tiny changes.
  - An alert episode starts when ≥ m of the last n points exceed k, and ends after 6 quiet points.
- **Settings:** k = 20, m = 9, n = 12 (grid search on the validation split).
- **Result (test):** recall 85.3 %, false-alarm case rate 2.0 %, balanced accuracy 91.7 %.

### 3.2 Isolation Forest
- **Where:** `aiops/detection/learned.py`; training in `aiops/detection/train.py`; features in `aiops/detection/features.py`
- **What:** a multivariate ML detector over all 8 metrics of a service at once. Each input is a signed, log-compressed z-score.
- **Why:** z-score looks at one metric at a time, but some faults only show as an unusual *combination* of metrics. Isolation Forest is the standard first multivariate anomaly model: it trains on normal data only (no fault labels), is fast, and copes with many features.
- **How:**
  - Build 200 random trees, each splitting on random features at random values until every point is isolated.
  - Normal points sit in dense regions and need many splits; anomalies are isolated in few. Score ≈ 2^(−average path length / c(n)).
  - Trained per application on the pre-fault windows of **train** cases only. The threshold is a high quantile of normal scores on the **validation** split.
- **Settings:** 200 trees, 512 samples per tree, threshold quantile 0.99–0.995, persistence 6-of-9 or 9-of-12.
- **Result (test):** recall 86.0 %, false-alarm case rate 4.7 %, balanced accuracy 90.7 %.

### 3.3 LSTM autoencoder (PyTorch)
- **Where:** `aiops/detection/learned.py` (`build_lstm_ae`, `lstm_raw`); training in `aiops/detection/train.py`
- **What:** a small neural network that learns to reproduce 2-minute windows of normal behaviour. A window it cannot reproduce is anomalous.
- **Why:** point-wise detectors miss *temporal* patterns such as a slow memory ramp or an oscillation. The LSTM autoencoder is the standard deep model for multivariate time-series anomaly detection, and it covers the project's PyTorch / deep-learning requirement. It also trains on normal data only.
- **How:** an encoder LSTM compresses 12 steps × 8 metrics into 32 numbers, and a decoder LSTM reconstructs the window. It is trained with mean-squared error on normal windows (8 epochs, Adam). Score = reconstruction error, with the threshold taken from validation normal windows.
- **Settings:** sequence length 12 (2 min at 10 s), hidden size 32, up to 120,000 training windows per application.
- **Result (test):** best single-detector recall (88.0 %) and fast (78 s median), but more false alarms (12.7 %). It is used as supporting evidence rather than to open incidents.

### 3.4 Log detector: template novelty and Poisson test
- **Where:** `aiops/detection/logs.py`
- **What:** per service and minute, flags (a) templates never seen in warm-up or in normal training data, (b) templates appearing far more than usual, and (c) high-volume templates that suddenly vanish (a crashed or stalled service).
- **Why:** log counts are event counts, and the Poisson distribution is the natural model for "how many times per minute". Comparing with each service's own baseline silences constant noise such as Sock Shop's `UnknownHostException: zipkin`.
- **How:** λ = mean count per minute in warm-up. A spike is flagged if P(X ≥ k | λ) < α and k ≥ 2λ + 5; a drop if P(X ≤ k | λ) < α and k ≤ 0.3λ. Events are stamped at the end of their minute, the moment the bucket is complete.
- **Settings:** α = 1e-10 (chosen on validation).
- **Result (test, cases with logs):** recall 48 %, balanced accuracy 57 %, the weakest detector. Logs change less clearly than metrics under these faults, so they supply **evidence** rather than opening incidents.

### 3.5 Trace detector: edge latency and error shift
- **Where:** `aiops/detection/traces.py`
- **What:** for each caller → callee edge, flags a robust-z latency jump or an error-rate increase of ≥ 5 percentage points with ≥ 5 errors. The anomaly is attributed to the callee.
- **Why:** traces show exactly which call slowed down, pointing straight at a dependency. Attributing to the callee is correct because edge latency includes the callee's processing time.
- **Settings:** latency k = 12 (validation), at least 5 requests per minute.
- **Result (test, cases with traces):** recall 92 %, balanced accuracy 84 %, the fastest detector (58 s median).

### 3.6 Score calibration and rule-based severity
- **Where:** `aiops/detection/base.py` (`score_from_ratio`), `aiops/detection/severity.py`
- **What:** each detector reports an exceedance ratio *r* (exactly 1 at its threshold), and score = 1 − 2^(−r), i.e. 0.5 at the threshold and 0.75 at twice it. Severity is **critical** if score ≥ 0.9, or ≥ 0.75 on a user-facing service or an error signal; **warning** if ≥ 0.6; otherwise **info**.
- **Why:** detectors produce numbers on different scales, and a common 0–1 score makes them comparable. Severity is rule-based on purpose, so an engineer can always see why something is critical.

### 3.7 Threshold tuning and choice of incident-trigger detectors
- **Where:** `aiops/detection/train.py` (`tune_zscore`, `_tune_threshold`, `tune_ensemble`)
- **What:** grid search on validation for every detector's threshold and persistence, then an evaluation of all **31 detector combinations** to choose which detectors may *open* an incident.
- **Why:** the objective is **balanced accuracy** = (recall + 1 − false-alarm rate) / 2, which values catching faults and staying quiet before them equally. Letting every detector open incidents gave **31 % false alarms**. The best combination on validation was **z-score + Isolation Forest**; the other detectors still contribute evidence.
- **Result (test):** recall **94.0 %**, false-alarm case rate **6.0 %**, balanced accuracy **94.0 %**, median delay 93 s.

---

## 4. Incident correlation

One fault produces many alerts: the faulty service, its callers, several metrics and several detectors. Correlation turns them into one incident, so one investigation is run instead of twenty.

### 4.1 Fingerprint deduplication
- **Where:** `aiops/correlation/grouping.py` → `dedup()`; fingerprint in `aiops/contracts/__init__.py`
- **What:** repeats of the same alert (service + signal + metric + detector) within 5 minutes collapse into one event with a counter and the highest score.
- **Why:** it is simple, deterministic and explainable. The detector is part of the fingerprint so that agreement between *different* detectors is kept as corroborating evidence. This fixed a real bug where a z-score alert was hidden inside an LSTM alert.

### 4.2 Union-find grouping over time and graph distance
- **Where:** `aiops/correlation/grouping.py` → `correlate()`; hop distance in `aiops/topology/graph.py`
- **What:** two events belong to the same incident if they are within 5 minutes of each other **and** their services are the same or at most 2 hops apart in the dependency graph. The connected groups are the incidents.
- **Why:** faults spread along call paths, so "close in time and close in the graph" captures one cascade while keeping unrelated problems apart. Union-find (disjoint sets) computes the connected groups efficiently and independently of event order.
- **Settings:** window 300 s, at most 2 hops. Groups without any trigger-detector event are recorded but capped at *info* and not investigated.
- **Result (test):** about 18.6 raw alerts per case become about 2 incidents, a compression of **9.7×**.

---

## 5. Root cause analysis

The core difficulty is that the service with the loudest symptom is often *not* the cause. If `cartservice` slows down, `frontend`, which calls it, slows down too, and RCA must point at `cartservice`. Faults travel **against** call direction, because a slow callee slows its callers, so RCA searches from the symptoms down the call edges. Four ranking methods are compared: two literature baselines, one graph algorithm, and the project's learned evidence score.

### 5.1 Service dependency graph
- **Where:** `aiops/topology/graph.py`; documented topologies in `dataset_pipeline/config/topology/*.yaml`
- **What:** a NetworkX directed graph per application (caller → callee) that merges edges observed in traces with the application's documented architecture. Each edge is marked observed, configured or both.
- **Why:** traces miss services that emit no spans (Online Boutique's `cartservice` and `redis`), and Sock Shop has no traces at all. The documented architecture fills those gaps while keeping observed and assumed edges distinguishable.

### 5.2 Per-service shift features
- **Where:** `aiops/rca/features.py`
- **What:** for each service and metric, compares the 5 minutes after the anomaly time with everything before it:
  - robust shift = Δmedian / robust scale
  - N-sigma shift = Δmean / standard deviation
  - onset time: when the service first deviated.
- **Why:** these are the raw facts every ranking method and the evidence bundle are built from.

### 5.3 N-sigma (baseline)
- **Where:** `aiops/rca/methods.py` → `nsigma()`
- **What:** ranks services by their largest mean shift in standard deviations.
- **Why:** the classic simple baseline in RCA papers; any proposed method must beat it.
- **Result (test, injection time):** AC@1 76.0 %.

### 5.4 BARO-style robust shift (baseline)
- **Where:** `aiops/rca/methods.py` → `baro()`
- **What:** ranks services by their largest median shift divided by a robust scale.
- **Why:** BARO is a strong published baseline on RCAEval, and its robust statistics are less disturbed by outliers than N-sigma.
- **Result (test):** AC@1 84.7 %.

### 5.5 Personalised PageRank (random walk)
- **Where:** `aiops/rca/methods.py` → `pagerank()`
- **What:** a random walker moves along the call graph from callers to callees, teleporting back to services in proportion to how anomalous they are. Services where it spends the most time rank highest.
- **Why:** this is the idea behind well-known RCA systems such as MonitorRank and MicroRCA. Many anomalous callers "vote" for the dependency they share, so probability mass collects at the common upstream cause rather than at the loudest symptom.
- **How:** edge weight caller → callee = 0.1 + the callee's anomaly; weak backward edges (×0.3) and self-loops stop the walker getting stuck. Solve r = (1 − α)·Pᵀr + α·v, where v = normalised anomaly scores, with `networkx.pagerank`.
- **Settings:** damping α = 0.85, backward weight 0.3.
- **Result (test):** AC@1 90.7 % at injection time, 83.3 % end-to-end.

### 5.6 Evidence-weighted score with learned weights (main method)
- **Where:** `aiops/rca/methods.py` (`evidence_features`, `evidence`); training in `aiops/rca/train.py`; used by `aiops/rca/engine.py`
- **What:** computes 9 interpretable features for each candidate service and combines them with weights learned by **logistic regression**.
- **Why:** it combines the strengths of the other methods (how anomalous, how early, how central) and stays explainable: each feature is a human-readable reason, and the learned weights show what matters. Logistic regression fits the data size. With 440 training cases a graph neural network would over-fit, while a linear model is stable and its coefficients can be reported.
- **Features:**

| Feature | Meaning |
|---|---|
| `severity`, `severity_rank` | How strongly the service itself changed |
| `temporal` | How early it went wrong compared with the earliest anomalous service (causes come first) |
| `precedence` | Share of its anomalous callers that went wrong *after* it |
| `coverage` | Share of the other anomalous services that call it directly or indirectly (it explains them) |
| `consistency` | Share of its direct callers that are anomalous |
| `cross_signal` | How many modalities (metrics, logs, traces) agree on it |
| `victim_penalty` | Latency up while its own CPU, memory and errors are flat, i.e. a likely victim |
| `pagerank` | Its Personalised PageRank score |

- **Training:** one row per (train case, service), label 1 for the true root cause, class-balanced logistic regression. Softmax turns scores into confidence-like percentages, and a small gap between the top two marks the result *ambiguous*.
- **Result (test):** AC@1 **91.3 %**, AC@3 98.0 %, MRR 0.949 at injection time; **82.7 %** end-to-end. Strongest learned (standardised) weights: `pagerank` +2.17, `temporal` +0.81, `coverage` +0.73, `victim_penalty` −0.46.

### 5.7 Causal path and evidence bundle
- **Where:** `aiops/rca/explain.py`
- **What:** the shortest call path from the user-facing service to the root cause (e.g. `frontend → checkoutservice → paymentservice`), plus numbered evidence E1, E2, … covering metric changes with before/after values, log lines, slow or failing calls, topology facts and onset times.
- **Why:** an engineer must be able to verify the conclusion. Evidence IDs also let the agent cite facts and let the grounding check verify every claim.

### 5.8 Fault-type classifier (gradient-boosted trees)
- **Where:** `aiops/rca/fault_classifier.py`; training in `aiops/rca/train.py`
- **What:** predicts the kind of fault (CPU, memory, disk, network delay, packet loss, socket exhaustion) from how the root-cause service's own metrics moved.
- **Why:** the runbook and action depend on the fault type, not only on the service. Gradient-boosted trees are the strongest standard method for small tabular data, handle missing metrics natively, and learn rules such as "latency up but CPU flat means network delay". Training uses RE1 and RE2 only, because RE3's fault codes are undocumented.
- **Settings:** scikit-learn `HistGradientBoostingClassifier`, 300 iterations, learning rate 0.05.
- **Result (test):** 89.2 % accuracy (86.8 % when applied to the *predicted* root cause).

### 5.9 Estimated incident onset
- **Where:** `aiops/detection/runner.py` → `estimated_onset()`
- **What:** moves the incident start back by each detector's known reaction lag (e.g. 9-of-12 persistence fires about 80 s after the deviation began) and ignores weak info-level blips.
- **Why:** RCA compares "before" with "after". If the before-window already contains faulty data, shifts are underestimated. This correction noticeably improved end-to-end accuracy.

---

## 6. Knowledge retrieval (RAG)

The knowledge base holds **10 runbooks** (one per failure mode), **3 application architecture notes** and **440 past-incident write-ups** generated from train cases only.

### 6.1 Past-incident write-ups
- **Where:** `aiops/knowledge/history.py`
- **What:** for each train case, a short post-mortem covering the application, root cause, fault type, observed symptoms, example log lines and the applicable runbook.
- **Why:** gives the system the "historical incident memory" the synopsis requires. Only train cases are used, so retrieval can never give away a test answer; an automated test enforces this.

### 6.2 Sentence embeddings (all-MiniLM-L6-v2)
- **Where:** `aiops/knowledge/index.py`
- **What:** turns every document and query into a 384-number vector, so that texts with similar meaning are close even with different words ("OOM killed" ≈ "memory exhausted").
- **Why:** keyword search fails on paraphrases. MiniLM is small, fast, widely used and runs on CPU in milliseconds. If it cannot be loaded, a **TF-IDF** index with the same interface is used instead.

### 6.3 FAISS similarity search with metadata filters
- **Where:** `aiops/knowledge/index.py` → `KnowledgeBase.search()`
- **What:** vectors are normalised so that inner product = cosine similarity, stored in a FAISS `IndexFlatIP`, and filtered by kind, application and fault type.
- **Why:** FAISS is the standard vector-search library and was in the planned stack. Exact search is used because the corpus is small (453 documents); approximate indexes would add complexity for no benefit.

### 6.4 MMR re-ranking
- **Where:** `aiops/knowledge/index.py`
- **What:** Maximal Marginal Relevance picks results that are relevant *and* different from those already picked: λ·relevance − (1 − λ)·similarity to the picked results.
- **Why:** without it, the top results can be near-identical past incidents, wasting the agent's context.
- **Settings:** λ = 0.7 for incidents.

### 6.5 Past-incident vote for the runbook
- **Where:** `aiops/agent/graph.py` → `retrieve_docs()`
- **What:** if similar past incidents had the same root-cause service and agree on a runbook, that runbook is preferred.
- **Why:** uses experience. When the fault type is uncertain, what fixed the same service before is a strong hint.
- **Result (test):** correct runbook ranked 1st **81.1 %**, in the top 3 **92.6 %**.

---

## 7. Investigation agent

### 7.1 LangGraph state machine
- **Where:** `aiops/agent/graph.py`
- **What:** a fixed graph of steps sharing one state: `validate → summarise → retrieve → reason → plan → safety → await_approval → record`.
- **Why:** LangGraph makes the agent explicit, inspectable and bounded. Each step is logged, there is a step limit, and approval is a real **pause** (interrupt) with saved state that resumes when the engineer decides. A free-running agent loop would be harder to control and explain.

### 7.2 LLM explanation with structured output
- **Where:** `aiops/agent/llm.py`
- **What:** when an Anthropic API key is set, Claude receives only the grounded context (ranked candidates, numbered evidence, retrieved documents). It must return JSON containing the explanation, an `action_id` from a fixed enum, the target, the steps and the cited evidence IDs.
- **Why:** LLMs explain evidence well but must not invent facts or commands. An enum-restricted schema makes proposals outside the allowlist impossible, and the root cause is decided *before* the LLM is called.

### 7.3 Deterministic template explainer
- **Where:** `aiops/agent/templates.py`
- **What:** builds the explanation and recommendation directly from the RCA result and the top runbook.
- **Why:** the system must work offline, without paid API access, and reproducibly. All reported results use this mode.

### 7.4 Action allowlist and safety gate
- **Where:** `aiops/agent/actions.py`
- **What:** 9 allowed actions, each with a fixed risk level (`collect_diagnostics` low, `restart_service` medium, `rollback_deployment` high, …). The gate rejects unknown actions, unknown targets, unsafe actions on datastores, and actions not listed in the retrieved runbook. A rejected proposal is replaced by a read-only diagnostic.
- **Why:** safety by construction. The proposer cannot lower a risk level or invent a command, everything above low risk needs approval, and approval records a **dry run** only.

### 7.5 Grounding check
- **Where:** `aiops/agent/grounding.py`
- **What:** rule-based verification. Every service named must be a candidate or appear in the evidence or a retrieved document; every cited evidence ID must exist; every metric named must appear in the evidence. A failing LLM answer is replaced by the template.
- **Why:** a simple, transparent and testable defence against hallucination, which matters more than fluency in incident response.
- **Result (test):** **100 %** of explanations grounded; recommended action fits the true fault's runbook in **91.8 %** of cases; triage takes 0.21 s (template mode).

---

## 8. Live mode

### 8.1 Causal windowing
- **Where:** `aiops/data/loader.py` → `CaseData.window()`
- **What:** at simulated time *now*, only **complete** buckets are visible: a 10 s metric bucket once t + 10 ≤ now, a 1-minute log or trace bucket once t + 60 ≤ now.
- **Why:** it guarantees no future data is used. A test proves that live, window-by-window alerts are **identical** to the offline run, so offline results transfer to live mode.

### 8.2 Replay feed and feed interface
- **Where:** `aiops/live/feed.py`
- **What:** `ReplayFeed` plays a recorded case at 1×–120×. `TelemetryFeed` is the interface a real cluster would implement, and `PrometheusFeed` documents the exact Prometheus, Loki and Jaeger queries it would use.
- **Why:** separating "where data comes from" from "what is done with it" means connecting a real cluster takes one class.

### 8.3 Tick loop with stable incident identity
- **Where:** `aiops/live/session.py`
- **What:** every 20 simulated seconds it takes the visible data, runs detection and correlates. A new group is matched to an existing live incident if they share trigger events, so the incident ID stays stable while it grows. Each incident is diagnosed **60 s** after it opens.
- **Why:** re-running causal detection on the visible data is simple and provably consistent with offline detection. The 60 s delay came from the live evaluation: accuracy was the same at 60, 120, 180 and 300 s, so diagnosing early saves about 2 minutes.
- **Result (test, live):** incident opened within 10 minutes for **92 %** of faults (median 112 s after the fault); AC@1 **84.7 %**; processing about 0.8 s per 20 s window at p95, i.e. **25× faster than real time**.

### 8.4 Server-Sent Events
- **Where:** `aiops/api/main.py` → `/api/live/sessions/{id}/stream`; UI in `dashboard/src/pages/Live.tsx`
- **What:** pushes each new event (anomaly, incident opened, diagnosis ready) to the browser over one long-lived HTTP connection.
- **Why:** simpler than WebSockets for one-way updates, works over plain HTTP, and resumes automatically after reconnecting.

---

## 9. Evaluation metrics

| Metric | Definition | Why it was chosen | File |
|---|---|---|---|
| Recall (≤ 5 min) | Share of cases with an alert within 5 min after the fault | Missing a real incident is the costliest error | `aiops/eval/detection_eval.py` |
| False-alarm case rate | Share of cases with an alert between warm-up and the fault | Alert fatigue is the problem the project addresses | `detection_eval.py` |
| Balanced accuracy | (recall + 1 − false-alarm rate) / 2 | Weighs both equally; used for all tuning | `detection_eval.py`, `detection/train.py` |
| AC@k | Share of cases whose true root cause is in the top k | Standard RCA metric, comparable with RCAEval papers | `aiops/eval/rca_eval.py` |
| MRR | Mean of 1 / rank of the true root cause | Rewards ranking the cause high even when not first | `rca_eval.py` |
| Compression ratio | Raw alerts / incidents | Measures noise reduction | `rca_eval.py` |
| Runbook hit@k | Correct runbook in the top k retrieved | Retrieval quality | `aiops/eval/agent_eval.py` |
| Grounding rate, action fit | Explanations without unsupported claims; action listed in the true fault's runbook | Trustworthiness and usefulness of the agent | `agent_eval.py` |
| Time to detect / diagnose, tick latency | Fault → incident, fault → diagnosis, processing per window | Can it run in real time? | `aiops/eval/live_eval.py` |

RCA is reported in two settings:
- **At injection time:** the standard RCAEval protocol, comparable with published papers.
- **End-to-end:** the anomaly time comes from the system's own detection and correlation. This is what a real deployment would get.

---

## 10. Summary table

| # | Algorithm | Stage | File | Main reason |
|---|---|---|---|---|
| 1 | Streaming zip reading + schema normalisation | Data | `dataset_pipeline/src/common.py` | Avoid 40 GB extraction; one schema |
| 2 | Count-weighted resampling | Data | `common.py`, `aiops/data/build_case_store.py` | Less noise and volume, correct averages |
| 3 | Metric harmonisation | Data | `aiops/data/harmonize.py` | One vocabulary across generations |
| 4 | Regex error detection | Data | `dataset_pipeline/src/load_logs.py` | Fast, transparent pre-filter |
| 5 | PII redaction | Data | `load_logs.py` | Privacy |
| 6 | Variable masking | Data | `load_logs.py` | Makes template mining possible |
| 7 | Drain3 | Data | `dataset_pipeline/src/build_log_templates.py` | Standard online log parser |
| 8 | Span parent→child resolution | Data | `dataset_pipeline/src/load_traces.py` | Observed dependency graph |
| 9 | Stratified case-level split | Data | `dataset_pipeline/src/create_splits.py` | No leakage, balanced splits |
| 10 | Robust z-score + persistence | Detection | `aiops/detection/base.py`, `zscore.py` | No training, explainable, outlier-proof |
| 11 | Isolation Forest | Detection | `aiops/detection/learned.py` | Multivariate, label-free |
| 12 | LSTM autoencoder | Detection | `aiops/detection/learned.py` | Temporal patterns; deep model |
| 13 | Poisson template test | Detection | `aiops/detection/logs.py` | Right model for event counts |
| 14 | Trace-edge shift | Detection | `aiops/detection/traces.py` | Points straight at the slow dependency |
| 15 | Score calibration + severity rules | Detection | `base.py`, `severity.py` | Comparable scores, auditable severity |
| 16 | Grid search + trigger-ensemble selection | Detection | `aiops/detection/train.py` | Data-driven thresholds, fewer false alarms |
| 17 | Fingerprint dedup | Correlation | `aiops/correlation/grouping.py` | Remove repeats |
| 18 | Union-find over time + graph | Correlation | `grouping.py`, `aiops/topology/graph.py` | One cascade = one incident |
| 19 | Dependency graph (NetworkX) | RCA | `aiops/topology/graph.py` | Who calls whom |
| 20 | N-sigma | RCA | `aiops/rca/methods.py` | Baseline |
| 21 | BARO-style robust shift | RCA | `methods.py` | Strong published baseline |
| 22 | Personalised PageRank | RCA | `methods.py` | Finds the shared dependency |
| 23 | Evidence score + logistic regression | RCA | `methods.py`, `aiops/rca/train.py` | Best accuracy, explainable weights |
| 24 | Gradient-boosted trees | RCA | `aiops/rca/fault_classifier.py` | Fault type → right runbook |
| 25 | Shortest path + evidence bundle | RCA | `aiops/rca/explain.py` | Verifiable explanation |
| 26 | Onset estimation | RCA | `aiops/detection/runner.py` | Clean before/after comparison |
| 27 | Past-incident write-ups | RAG | `aiops/knowledge/history.py` | Historical memory without leakage |
| 28 | Sentence embeddings (MiniLM) | RAG | `aiops/knowledge/index.py` | Meaning-based search |
| 29 | FAISS cosine search | RAG | `index.py` | Standard vector search |
| 30 | MMR | RAG | `index.py` | Diverse results |
| 31 | Past-incident runbook vote | RAG | `aiops/agent/graph.py` | Learn from experience |
| 32 | LangGraph state machine | Agent | `aiops/agent/graph.py` | Controlled workflow with approval pause |
| 33 | LLM with JSON schema | Agent | `aiops/agent/llm.py` | Readable explanation, no invented actions |
| 34 | Template explainer | Agent | `aiops/agent/templates.py` | Offline, reproducible |
| 35 | Allowlist + safety gate | Agent | `aiops/agent/actions.py` | Safety by construction |
| 36 | Grounding check | Agent | `aiops/agent/grounding.py` | Hallucination defence |
| 37 | Causal windowing | Live | `aiops/data/loader.py` | No future data |
| 38 | Replay feed / feed interface | Live | `aiops/live/feed.py` | Swap replay for a real cluster easily |
| 39 | Tick loop + stable incident ids | Live | `aiops/live/session.py` | Real-time incident tracking |
| 40 | Server-Sent Events | Live | `aiops/api/main.py` | Push updates to the dashboard |

---

## 11. Results at a glance

| Area | Result (test split, 150 cases) |
|---|---|
| Detection (z-score + Isolation Forest trigger) | Recall 94.0 %, false-alarm case rate 6.0 %, balanced accuracy 94.0 %, median delay 93 s |
| RCA at injection time | Evidence-weighted AC@1 **91.3 %**, AC@3 98.0 %, MRR 0.949 (N-sigma 76.0 %, BARO 84.7 %, PageRank 90.7 %) |
| RCA end-to-end | AC@1 82.7 % (PageRank 83.3 %, BARO 74.0 %, N-sigma 70.7 %) |
| Fault type | 89.2 % |
| Alert correlation | 9.7× compression |
| Retrieval | Correct runbook 1st 81.1 %, top-3 92.6 % |
| Agent | 100 % grounded, action fits fault 91.8 %, triage 0.21 s |
| Live mode | 92 % of faults detected within 10 min (median 112 s), AC@1 84.7 %, 25× faster than real time |

**Limitations**
- The log detector is weak as a trigger (balanced accuracy 0.57), so it is used only as evidence.
- RE3 fault codes are undocumented, so RE3 is scored on the root-cause service only.
- Results use the template explainer; Claude-written explanations require an API key and are not evaluated.
- Live mode replays recorded data. A real cluster needs `PrometheusFeed` implemented and a monitoring stack.
- Confidence values are softmax scores, not calibrated probabilities.

Full numbers: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). Setup and run instructions: [README.md](README.md).
