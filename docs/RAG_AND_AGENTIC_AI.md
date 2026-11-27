# RAG and agentic AI in incident management (Phase 15)

The knowledge base and the LangGraph agent are described in [PROJECT.md](../PROJECT.md) and
[ALGORITHMS.md](../ALGORITHMS.md). This page covers how Phase 15 scopes them to a project and how
an investigation is started, replaced and approved.

## What the agent may and may not do

| May | May not |
|---|---|
| Read the incident's anomalies and the deterministic RCA | Choose the root cause (the RCA does) |
| Retrieve runbooks, application notes and past incidents | Retrieve past incidents of another dataset variant (variant projects) |
| Write an explanation that cites evidence ids; it must pass the grounding check | Claim anything without evidence (ungrounded output is flagged in red) |
| Propose **one** action from the allowlist in `aiops/agent/actions.py` | Execute anything: approval records a dry run only |
| | Resolve an incident: only a person can, with a note |

## Project-scoped retrieval

`KnowledgeBase.search(..., sources=[variant])` keeps only past incidents whose source case belongs to
that variant (`aiops/knowledge/index.py::_ok`). Runbooks and application notes are general knowledge
and stay available to every project. Past incidents come only from train-split cases.

| Project | `knowledge_sources` passed to the agent | Past incidents retrievable |
|---|---|---|
| Dataset variant (e.g. RE3-TT) | `["RE3-TT"]` | RE3-TT train cases only |
| Original project | none | train cases of all variants of the same application |

The project's *AI investigation* section also has a knowledge search box that uses the same scope
(`GET /api/projects/{pid}/knowledge`).

## Running and re-running an investigation

`POST /api/incidents/{id}/investigate` (engineer, CSRF; allowed in Open, Investigating, Root cause
identified, Awaiting approval and Reopened):

1. Loads the incident's recorded case, re-runs detection over it (the RCA uses every service's anomalies
   as context) and rebuilds the incident itself from its stored anomaly events, so the incident's evidence
   does not change.
2. Records a snapshot of the previous result (`investigation_superseded`: RCA status, top candidate, score,
   explanation start, recommendation) so history is kept, then removes the old RCA and investigation rows.
3. Marks still-open recommendations `superseded`.
4. Runs RCA and the agent with project-scoped retrieval. Status: Investigating → Root cause identified
   (only if conclusive) → Awaiting approval (only if the new recommendation needs approval).
5. On failure the transaction is rolled back (the previous result stays), the API answers 502 and writes
   `investigation_failed` in a separate transaction.

## Recommendations and approval

| Allowlisted action | Risk | Needs approval | Read-only |
|---|---|---|---|
| collect_diagnostics, investigate_network, manual_investigation | low | no | yes |
| scale_out, raise_resource_limits, restart_service, reschedule_pod, tune_connection_pool | medium | yes | no |
| rollback_deployment | high | yes | no |

* The risk and approval fields come from the allowlist; a proposer (agent or person) cannot lower them.
* The safety gate (`check()`) refuses actions not on the allowlist, targets that are not services of
  the application, and disruptive actions on datastores. Engineers proposing an action go through the
  same gate.
* Approving a **non-read-only** action records a dry run and moves the incident to *Remediating*.
  Approving a read-only diagnostic records it without claiming remediation. Rejecting returns the
  incident to *Root cause identified*.
* The reviewer is always the signed-in user; a reviewer field in the request body is ignored.
* The incident is resolved only when a person sets *Resolved* with a note.

## LLM status on this machine

No `ANTHROPIC_API_KEY` is configured on the development laptop, so every explanation in the
screenshots comes from the template explainer (`aiops/agent/templates.py`). LLM mode is implemented
but has not been tested end to end.
