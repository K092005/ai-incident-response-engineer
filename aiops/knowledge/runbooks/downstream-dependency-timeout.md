---
id: RB-VICTIM
title: Service degraded by a slow or failing dependency
fault_types: [ANY]
applies_to: victims
signals: [latency_p90, error]
risk_level: low
action_ids: [collect_diagnostics, manual_investigation]
---
## Symptoms
- A service's latency or error rate rises, but its **own** CPU, memory, disk and sockets are normal.
- Its trace spans show that the extra time is spent waiting on calls to another service.

## How to confirm
1. Follow the call graph downward and find the dependency whose degradation started **earlier**.
2. The real root cause usually shows its own resource anomaly (CPU, memory, disk, sockets) or network symptoms.

## Remediation
1. Fix the dependency (see its runbook). Restarting the victim does not help.
2. Short term: enable or verify timeouts, circuit breakers and fallbacks so the victim fails fast instead of piling up requests.

## Risk and rollback
Read-only diagnosis; no change to the victim service is needed.
