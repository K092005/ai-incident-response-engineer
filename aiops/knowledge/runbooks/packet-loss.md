---
id: RB-LOSS
title: Packet loss affecting a service
fault_types: [PACKET_LOSS]
signals: [error, latency_p90, throughput]
risk_level: medium
action_ids: [investigate_network, reschedule_pod, restart_service, collect_diagnostics]
---
## Symptoms
- Errors, retries and timeouts on calls into one service. Tail latency (p90/p99) spikes because of TCP retransmissions, while median latency moves less.
- Throughput of the service drops; callers log connection resets, `upstream connect error`, `UNAVAILABLE` or 503s.
- Resource metrics of the service itself look normal.

## How to confirm
1. Error rate rises on edges into the suspected service; other edges are clean.
2. Tail latency rises much more than median latency (the retransmission signature).
3. Check interface drop and retransmit counters on the node and the proxy/sidecar logs.

## Remediation
1. **investigate_network**: check node NIC errors, MTU, CNI/mesh health, and remove any fault-injection rule.
2. **reschedule_pod**: move the pod off a faulty node.
3. **restart_service**: restart the sidecar/pod if its proxy is in a bad state.

## Risk and rollback
Rescheduling and restarting drop in-flight requests (medium risk, needs approval).
