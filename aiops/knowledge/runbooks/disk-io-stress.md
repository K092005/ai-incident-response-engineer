---
id: RB-DISK
title: Disk I/O contention on a service or node
fault_types: [DISK_IO_STRESS]
signals: [disk_io, latency_p90, cpu]
risk_level: medium
action_ids: [reschedule_pod, collect_diagnostics, raise_resource_limits]
---
## Symptoms
- Disk read/write activity of one service (or its node) jumps far above normal.
- Latency of that service rises, especially for operations that touch disk (logging, persistence, caches, databases).
- CPU may show iowait; throughput may drop.

## How to confirm
1. The disk I/O metric of the suspected service is the first and largest deviation.
2. Check whether another process on the same node is generating I/O (noisy neighbour) or the service itself is writing heavily (log storm, compaction, runaway export).
3. Check free disk space: a full disk turns slow I/O into hard errors.

## Remediation
1. **collect_diagnostics**: identify the process and files responsible for the I/O.
2. **reschedule_pod**: move the affected pod to a less loaded node if the cause is a noisy neighbour.
3. **raise_resource_limits**: raise I/O limits or use a faster storage class if the workload legitimately needs it.
4. Reduce log verbosity if a log storm is the cause.

## Risk and rollback
Rescheduling restarts the pod. For stateful services (databases), moving storage is high-risk: escalate instead.
