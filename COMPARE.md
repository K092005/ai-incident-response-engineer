# How this project compares with alternatives

**Evidence rules for this document.** Numbers for *this* system come from [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) (150 held-out RCAEval test cases). The only head-to-head measurements are against the baselines we implemented and ran on the same cases (N-sigma, a BARO-style robust shift, personalised PageRank). Statements about commercial or open-source products describe their **publicly documented capabilities**; we did not run them, so no accuracy, speed or price comparison with them is claimed. Anything not backed by our own measurement is marked **(assumption)** or **(needs evaluation)**.

---

## 1. The problem

A fault in one microservice spreads to its callers; dozens of alerts fire across services, and the on-call engineer must find the originating service and fault type, decide what to do, and do it safely. The expensive part is the first minutes of triage.

## 2. Current alternatives

| # | Alternative | What it is |
|---|---|---|
| A | **Manual triage** with dashboards and threshold alerts (e.g. Prometheus + Alertmanager + Grafana) | Engineers read graphs, logs and traces by hand; Alertmanager groups and deduplicates alerts by labels |
| B | **Commercial observability / AIOps platforms** (e.g. Dynatrace Davis AI, Datadog Watchdog, PagerDuty event intelligence, Splunk ITSI) | Hosted products that collect telemetry, detect anomalies, group events and, in some cases, suggest probable root causes using topology |
| C | **Research RCA algorithms** (e.g. those packaged in RCAEval: N-sigma, BARO, CIRCA, RCD, MicroCause, PageRank-style walks) | Algorithms that rank root-cause services given telemetry and a known anomaly time; usually scripts, not systems |
| D | **LLM incident assistants** (research such as RCACopilot; general chat assistants used ad hoc) | Language models that summarise incidents and suggest causes or steps from logs and history |

## 3. Limitations of those alternatives

| Alternative | Limitations relevant to this problem |
|---|---|
| A Manual | Slow and dependent on expertise; label-based grouping does not know that a slow caller is a victim of its callee; no ranking of causes |
| B Commercial | Proprietary models (hard to inspect or reproduce); require sending telemetry to a vendor; licence costs; results cannot be compared on a public benchmark without running them **(assumption: based on their hosted, closed-source nature)** |
| C Research | Usually assume the anomaly time is given; no detection, correlation, explanation, approval workflow or UI; often evaluated without strict train/validation/test separation |
| D LLM assistants | Can state causes not supported by the data (hallucination); outputs are hard to verify; giving them write access to infrastructure is risky |

## 4. Main features of this application

End-to-end pipeline (5 detectors → correlation → evidence-weighted RCA with fault type → retrieval of runbooks and past incidents → LangGraph agent → human approval), batch and live (streamed) modes, a dashboard with sign-in and roles, and a leak-free evaluation on a public benchmark. Details: [PROJECT.md](PROJECT.md).

## 5. Unique selling points

1. **Evidence-cited ranking**: reason codes, propagation path and numbered evidence for every candidate; the explanation must cite them.
2. **Evaluated end to end and live**, not only with the fault time given; a test proves live alerts equal batch alerts (no look-ahead).
3. **Safety by construction**: allowlisted actions, grounding check, human approval, dry run, audit trail, authenticated and role-checked API.
4. **Reproducible**: public data, case-level split, validation-only tuning, test split used once, tests guarding against label leakage.
5. **Runs locally on a laptop CPU** without a GPU, database server or LLM key.

## 6. Feature comparison

✓ = provided, ✗ = not provided, ~ = partly / depends on product or configuration, ? = not verified by us.

| Capability | This project | A Manual + Alertmanager | B Commercial platforms | C Research RCA scripts | D LLM assistants |
|---|---|---|---|---|---|
| Multi-signal anomaly detection (metrics, logs, traces) | ✓ (5 detectors) | ~ (static thresholds) | ✓ ? | ✗ (assume anomaly time) | ✗ |
| Alert grouping into incidents | ✓ (time + dependency graph) | ~ (by labels) | ✓ ? | ✗ | ✗ |
| Ranked root-cause services | ✓ | ✗ | ~ ? | ✓ | ~ (free text) |
| Fault-type prediction | ✓ (6 types, RE1/RE2) | ✗ | ? | ~ | ~ |
| Evidence shown for each claim | ✓ (E1…En, grounding check) | n/a | ? | ✗ | ✗ / ~ |
| Runbook + similar-incident retrieval | ✓ | ✗ | ~ ? | ✗ | ~ |
| Human approval before any action | ✓ (dry run) | n/a | ~ ? | ✗ | ✗ |
| Live / streaming operation | ✓ (replayed recordings) | ✓ | ✓ | ✗ | ~ |
| Real production data sources | ✗ (**Planned**: Prometheus feed) | ✓ | ✓ | ✗ | ~ |
| Inspectable / open models | ✓ | ✓ | ✗ | ✓ | ~ |
| Public-benchmark accuracy reported | ✓ | ✗ | ✗ ? | ✓ (some) | ✗ |
| Sign-in, roles, audit trail | ✓ | ~ | ✓ | ✗ | ~ |

## 7. Technical advantages (with evidence)

| Claim | Evidence |
|---|---|
| Ranks the true cause first more often than the implemented baselines when the fault time is given | AC@1 91.3% vs PageRank 90.7%, BARO-style 84.7%, N-sigma 76.0%; MRR 0.949 vs 0.945 / 0.904 / 0.849 (same 150 cases) |
| End to end, matches the best baseline and clearly beats the simpler ones | AC@1 82.7% vs PageRank 83.3%, BARO-style 74.0%, N-sigma 70.7% |
| Detector selection avoids alert floods | union of all detectors: recall 98% but 31.3% false-alarm case rate; chosen trigger pair: recall 94%, false-alarm case rate 6% |
| Reduces alert volume | 18.6 raw alerts → 2.04 incidents per case (9.7×) |
| Live mode is causal | `test_live_matches_batch_detection` passes |
| Retrieval finds the right runbook | hit@1 81.1%, hit@3 92.6% (122 RE1/RE2 cases) |

Note: our "BARO-style" baseline is a simplified reimplementation of BARO's robust-shift idea, not the original code, so it is not a reproduction of the BARO paper's numbers.

## 8. Usability advantages

One page per incident answers "what, where, why, what next": timeline, ranking with reasons, graph, evidence, explanation, retrieved runbook, recommended action and audit trail. Live mode shows the incident appear and the diagnosis arrive. Viewer and engineer roles see the same information; only engineers see action controls. Loading, error and empty states, keyboard access and a mobile layout were checked in the browser (see IMPLEMENTATION.md §C). **(needs evaluation)**: no user study has measured time-to-diagnosis with real engineers.

## 9. Security and reliability considerations

- Strengths: authenticated API with server-side sessions, scrypt hashes, CSRF tokens, role checks on the backend, rate-limited sign-in, CSP and other headers, input limits, 47 security tests; agent cannot execute actions; grounding check on explanations.
- Weaknesses vs mature platforms: no SSO/MFA, no account UI, in-process session/limiter state (single worker), SQLite default, no high-availability setup, no formal penetration test.

## 10. Performance considerations

Live mode processes a 20 s window in 209 ms (p50) / 796 ms (p95) on a laptop CPU with three sessions in parallel, about 25× faster than real time. Batch replay of a case takes seconds. Scaling to hundreds of services or high-cardinality production telemetry is **(needs evaluation)**.

## 11. Cost considerations

The software uses open-source components and runs on a laptop CPU; the optional LLM adds per-call API cost, and the template explainer has none. We have no measured cost comparison with commercial platforms, whose pricing depends on vendor contracts **(assumption: hosted platforms charge by host, data volume or seat)**.

## 12. Scalability considerations

Stateless request handling; heavy work per case is bounded (one case at a time per request; max 3 live sessions). Limits today: live sessions and the sign-in limiter are in memory (one API worker), SQLite for storage, and per-application models trained offline. A production version would move session state to a shared store, use MySQL/PostgreSQL, and stream real telemetry. **(needs evaluation)** beyond the three benchmark applications (11, 15 and 64–68 components).

## 13. Trade-offs and limitations

- Replays recordings; not yet connected to a real cluster.
- Interpretable, small models instead of large learned ones: easier to explain and train, possibly less accurate on unseen fault kinds.
- End-to-end accuracy (82.7%) is lower than with the fault time given (91.3%) because the onset must be estimated.
- RE3 is small (21 test cases) and its fault types are undocumented; logs are weak as an incident trigger.
- LLM explanations are implemented but unevaluated (no API key on the dev machine).

## 14. Where competing solutions may be better

- **Commercial platforms**: broad integrations, real-time ingestion at scale, high availability, vendor support and features beyond RCA (APM, SLOs, paging). For an organisation that already uses one, they are the practical choice.
- **Manual triage by experienced engineers**: novel fault types and business context that no model has seen.
- **Specialised research methods**: specific fault classes (e.g. code-level faults with call-stack data) or settings with causal-discovery assumptions we do not model.
- **PageRank alone**: end to end it matched our ranker (83.3% vs 82.7%) at lower complexity; the learned ranker's advantage shows mainly when the anomaly time is accurate.

## 15. Evidence supporting the claimed advantages

All numbers: `artifacts/eval/*.json`, summarised in EVALUATION_RESULTS.md and on the dashboard's Evaluation page; regenerated by `python -m aiops.build_all eval report`. Leakage and causality guarantees: `tests/test_data_and_api.py`, `tests/test_live.py`. Security properties: `tests/test_security.py`. Browser verification: IMPLEMENTATION.md §C.

## 16. Concise pitch for evaluators

Most tools either alert or rank; this one does the whole first-response loop, from detection through correlation, evidence-cited root cause, runbook and a safe proposal, and stops at a human decision. It is measured on a public benchmark without leakage, beats standard baselines when the fault time is known and matches the best one end to end, and every claim it makes can be traced to a piece of evidence.

## 17. Future opportunities to differentiate further

1. Connect real telemetry (`PrometheusFeed`) and evaluate on live chaos experiments.
2. Measure LLM explanation quality and engineer time-to-diagnosis in a user study.
3. Calibrated confidences so "70%" means 70%.
4. Learn from approvals/rejections (feedback loop into the ranker and runbook retrieval).
5. Log-sequence models to make logs a reliable trigger.
6. SSO/MFA and multi-tenant deployment.
