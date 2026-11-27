---
id: RB-SOCKET
title: Socket / connection exhaustion
fault_types: [SOCKET_EXHAUSTION]
signals: [sockets, error, latency_p90]
risk_level: medium
action_ids: [tune_connection_pool, restart_service, collect_diagnostics]
---
## Symptoms
- The number of open sockets/connections of one service climbs far above normal.
- New connections fail: `too many open files`, `connection refused`, `cannot assign requested address`, connection-pool timeouts.
- Errors and latency rise at the service and at its callers.

## How to confirm
1. The socket count of the suspected service is the first and largest deviation.
2. Look for connection leaks (connections opened per request and never closed), missing keep-alive, or a client that stopped reusing connections.
3. Check file-descriptor limits and TIME_WAIT counts.

## Remediation
1. **collect_diagnostics**: record open connections by destination (who holds them).
2. **tune_connection_pool**: cap the pool size, enable keep-alive/reuse, shorten idle timeouts, and raise the FD limit if legitimately needed.
3. **restart_service**: releases leaked sockets immediately (temporary relief).

## Risk and rollback
Pool tuning is a configuration change: apply it to one replica first. Restarts drop in-flight requests.
