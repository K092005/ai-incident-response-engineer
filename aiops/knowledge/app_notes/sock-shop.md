---
id: APP-SS
title: Sock Shop - architecture notes
application: sock-shop
---
Weaveworks' Sock Shop demo: an online sock store with Java (Spring Boot), Go and Node.js services.

## Services and call paths
- **front-end** (user-facing, Node.js): calls catalogue, carts, orders and user; keeps sessions in **session-db** (redis).
- **orders**: calls carts, user, payment and shipping; stores orders in **orders-db** (MongoDB).
- **carts** -> carts-db (MongoDB); **catalogue** -> catalogue-db (MySQL); **user** -> user-db (MongoDB).
- **shipping** publishes shipment messages to **rabbitmq**; **queue-master** consumes them.
- rabbitmq-exporter only exports RabbitMQ metrics.

## Critical paths
- Browse: front-end -> catalogue -> catalogue-db.
- Cart: front-end -> carts -> carts-db.
- Checkout: front-end -> orders -> (carts, user, payment, shipping -> rabbitmq).

## Telemetry notes
- No distributed traces are available for Sock Shop in this dataset, so diagnosis relies on metrics, logs and the documented topology above.
- Every Sock Shop case logs `UnknownHostException: zipkin` constantly (tracing backend not deployed). This is background noise, not a fault.
