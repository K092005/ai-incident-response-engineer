---
id: RB-DB
title: Datastore (database / cache / queue) slowdown
fault_types: [CPU_SATURATION, MEMORY_LEAK, DISK_IO_STRESS, NETWORK_DELAY, PACKET_LOSS, SOCKET_EXHAUSTION]
applies_to: datastores
signals: [latency_p90, cpu, disk_io, sockets]
risk_level: high
action_ids: [collect_diagnostics, scale_out, manual_investigation]
---
## Symptoms
- A database, cache or message queue (`*-db`, `*-mongo`, `*-mysql`, `redis`, `rabbitmq`) shows rising latency or resource usage.
- **Every** service that uses it slows down or errors at about the same time, while their own resources stay normal.
- Connection-pool timeouts appear in the callers' logs.

## How to confirm
1. Several callers of the same datastore degrade together, and the datastore deviated first.
2. Check slow-query logs, lock waits, cache hit rate, disk usage and connection counts on the datastore.

## Remediation
1. **collect_diagnostics**: slow queries, locks, connection count, disk usage.
2. Kill or throttle a runaway query or batch job if one is found (manual, needs the database owner).
3. **scale_out**: add read replicas or cache nodes if the datastore is simply overloaded.
4. **manual_investigation**: failover, restore or schema changes are never automated.

## Risk and rollback
Any state-changing datastore action is **critical** risk: human approval and a tested rollback plan are mandatory.
