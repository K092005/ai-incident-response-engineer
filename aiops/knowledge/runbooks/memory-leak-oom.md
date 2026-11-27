---
id: RB-MEM
title: Memory leak / memory exhaustion (OOM risk)
fault_types: [MEMORY_LEAK]
signals: [mem, latency_p90, error]
risk_level: medium
action_ids: [restart_service, raise_resource_limits, rollback_deployment, collect_diagnostics]
---
## Symptoms
- Memory of one service grows steadily (a ramp, not a spike) well above its baseline.
- As memory approaches the container limit: garbage-collection pauses, rising latency, and eventually OOM kills (pod restarts, `OutOfMemoryError`, `OOMKilled`).
- After an OOM kill the service briefly disappears (errors and refused connections at its callers), then recovers, and the ramp starts again.

## How to confirm
1. The memory curve of the suspected service started rising first; other services' memory is flat.
2. Look for GC or OOM messages in that service's logs and for restart counts in the orchestrator.
3. Correlate with a recent release: leaks usually arrive with new code or a new traffic pattern.

## Remediation
1. **collect_diagnostics**: take a heap dump or memory profile while memory is high.
2. **restart_service**: a rolling restart releases leaked memory immediately (temporary relief only).
3. **raise_resource_limits**: buys time if growth is slow; it is not a fix.
4. **rollback_deployment**: if the leak started with a release, roll back.

## Risk and rollback
Restarts drop in-flight requests; do them one replica at a time. Rolling back a release is high-risk and needs approval.
