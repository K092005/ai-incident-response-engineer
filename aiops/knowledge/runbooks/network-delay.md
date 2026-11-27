---
id: RB-NETDELAY
title: Network latency on calls into a service
fault_types: [NETWORK_DELAY]
signals: [latency_p50, latency_p90, throughput]
risk_level: low
action_ids: [investigate_network, reschedule_pod, collect_diagnostics]
---
## Symptoms
- Latency of one service and of every call **into** it rises sharply, while its CPU and memory stay flat.
- Callers' latency rises by roughly the same added delay; throughput falls as connections stay busy longer.
- Timeouts appear at callers if the added delay exceeds their timeout budget.

## How to confirm
1. Trace spans: the extra time is on edges going **into** the suspected service, not inside its own processing.
2. The service's own resources are flat. Latency without a CPU or memory change points at the network path rather than the code.
3. Check node-level network metrics, network policies, sidecar/proxy (Envoy/Istio) health, and recent mesh configuration changes (traffic shaping, fault-injection rules).

## Remediation
1. **investigate_network**: check the pod's node, interface errors, mesh/proxy configuration and any active traffic-shaping or fault-injection rule.
2. **reschedule_pod**: move the pod to a healthy node if the problem is node-local.
3. Remove any stray delay or fault-injection rule left in the service mesh.

## Risk and rollback
Investigation is read-only. Rescheduling restarts the pod (medium risk).
