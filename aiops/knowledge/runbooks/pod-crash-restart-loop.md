---
id: RB-CRASH
title: Service crash / restart loop
fault_types: [MEMORY_LEAK, UNKNOWN]
signals: [throughput, error, mem]
risk_level: medium
action_ids: [collect_diagnostics, rollback_deployment, restart_service]
---
## Symptoms
- The service's throughput drops to (near) zero and its metrics/logs stop or reset; memory falls abruptly (the process restarted).
- Callers log `connection refused`, `UNAVAILABLE`, `no healthy upstream` or 503.
- Its log volume drops sharply, then startup messages appear.

## How to confirm
1. The orchestrator shows restarts or CrashLoopBackOff for the pod.
2. The last log lines before each restart contain the reason (OOM, panic, unhandled exception, failed health check).

## Remediation
1. **collect_diagnostics**: previous container logs, exit code, orchestrator events.
2. **rollback_deployment**: if crashes began after a release.
3. **restart_service**: only helps for transient failures; it is useless in a crash loop.

## Risk and rollback
Rollback is high-risk and needs approval. Keep the failing version's logs for the post-mortem.
