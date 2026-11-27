# Service Dependency Graph Summary

Derived exclusively from observed trace parent/child span relationships (combined_dependency_edges.csv). An edge here is an OBSERVED call, not a configured or assumed one; a dependency edge existing is not evidence of causality for any particular incident - that inference belongs to RCA, not to this graph.

## online-boutique
- Nodes (services observed in traces): 7
- Edges total: 12  (cross-service: 9, intra-service self-loops: 3)
- Top 5 edges by observed request volume:
  - `frontend -> frontend`: 18304855 requests, error_rate=0.002, mean_latency_ms=26.95
  - `frontend -> productcatalogservice`: 8491619 requests, error_rate=0.0, mean_latency_ms=0.03
  - `frontend -> currencyservice`: 5330143 requests, error_rate=0.0, mean_latency_ms=0.43
  - `recommendationservice -> recommendationservice`: 1305023 requests, error_rate=0.0001, mean_latency_ms=32.86
  - `frontend -> recommendationservice`: 1304759 requests, error_rate=0.0, mean_latency_ms=33.89

## train-ticket
- Nodes (services observed in traces): 27
- Edges total: 82  (cross-service: 55, intra-service self-loops: 27)
- Top 5 edges by observed request volume:
  - `ts-station-service -> ts-station-service`: 27624040 requests, error_rate=0.0, mean_latency_ms=1.06
  - `ts-travel2-service -> ts-travel2-service`: 5001816 requests, error_rate=0.0, mean_latency_ms=15.58
  - `ts-train-service -> ts-train-service`: 4945105 requests, error_rate=0.0, mean_latency_ms=4.47
  - `ts-route-service -> ts-route-service`: 4036278 requests, error_rate=0.0, mean_latency_ms=4.74
  - `ts-basic-service -> ts-basic-service`: 3335607 requests, error_rate=0.0, mean_latency_ms=7.42
