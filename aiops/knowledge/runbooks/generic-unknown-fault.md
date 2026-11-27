---
id: RB-GENERIC
title: Unclassified anomaly - general triage procedure
fault_types: [UNKNOWN, ANY]
signals: [cpu, mem, latency_p90, error, throughput]
risk_level: low
action_ids: [collect_diagnostics, manual_investigation]
---
## Symptoms
- Anomalies were detected but they do not match a known fault signature, or the root-cause ranking is ambiguous.

## How to proceed
1. Start from the highest-ranked candidate and check what changed first (metrics, logs, traces).
2. Check recent deployments, configuration changes and infrastructure events around the incident start time.
3. Compare with similar past incidents retrieved by the system.
4. Narrow down with targeted diagnostics before taking any state-changing action.

## Remediation
1. **collect_diagnostics** on the top candidates.
2. **manual_investigation**: escalate to the service owner with the evidence bundle attached.

## Risk and rollback
Read-only. No automated action is recommended when the cause is unknown.
