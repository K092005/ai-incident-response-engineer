---
id: APP-TT
title: Train Ticket - architecture notes
application: train-ticket
---
Fudan University's Train Ticket benchmark: a railway ticketing system of ~40 Spring Boot services, each with its own database (`ts-<name>-mongo` / `-mysql`).

## Structure
- **ts-ui-dashboard** is the user-facing gateway (nginx + UI).
- **ts-auth-service** and **ts-user-service** handle login and users; **ts-verification-code-service** handles captcha.
- Search and booking: ts-travel-service / ts-travel2-service (trains), ts-route-service, ts-station-service, ts-train-service, ts-basic-service, ts-price-service, ts-seat-service, ts-config-service, ts-ticketinfo-service, ts-travel-plan-service, ts-route-plan-service.
- Orders: ts-order-service / ts-order-other-service, ts-preserve-service / ts-preserve-other-service, ts-cancel-service, ts-rebook-service, ts-execute-service.
- Payments: ts-payment-service, ts-inside-payment-service; extras: ts-food-service, ts-consign-service, ts-assurance-service, ts-contacts-service, ts-security-service, ts-notification-service, ts-voucher-service.

## Critical paths
- Search: ui-dashboard -> travel/travel2 -> route, station, train, basic, price, seat.
- Booking: ui-dashboard -> preserve -> security, contacts, travel, seat, order, assurance, food, consign, user, notification.
- **ts-basic-service** and **ts-station-service** are called by many others, so a fault there spreads widely.

## Telemetry notes
- Traces cover 27 of the 68 components; the rest are diagnosed from metrics and logs.
- Each service's database follows the naming convention, so a slow `ts-x-mongo` mainly affects `ts-x-service` first.
