---
id: RB-CPU
title: CPU saturation on a service
fault_types: [CPU_SATURATION]
signals: [cpu, latency_p90, throughput]
risk_level: medium
action_ids: [scale_out, raise_resource_limits, restart_service, collect_diagnostics]
---
## Symptoms
- CPU usage of one service climbs far above its normal level (often to its container limit) and stays there.
- That service's p50/p90 latency rises; its callers' latency rises shortly after (they wait on it).
- Throughput may flatten or fall because requests queue up; timeouts appear upstream if the saturation lasts.

## How to confirm
1. Compare the service's CPU with its own baseline: a multi-sigma jump that starts **before** its callers' latency rises points at this service as the origin.
2. Check whether the container is CPU-throttled (usage pinned at the limit).
3. Check request rate: if traffic itself jumped, this is load, not a fault. If traffic is flat and CPU is up, something inside the service is burning CPU (hot loop, runaway job, noisy co-located process, stress injection).
4. Look for a recent deployment or config change on the service.

## Remediation
1. **scale_out**: add replicas to spread load (safe first step if the service is stateless).
2. **raise_resource_limits**: raise the CPU limit/request if the service is legitimately starved.
3. **restart_service**: only if a single replica is stuck in a runaway loop; restart one pod at a time.
4. **collect_diagnostics**: capture a CPU profile or thread dump before restarting so the cause is not lost.

## Risk and rollback
Scaling out is low-risk for stateless services; revert by scaling back. Restarting drops in-flight requests on that pod. Never restart all replicas at once.
