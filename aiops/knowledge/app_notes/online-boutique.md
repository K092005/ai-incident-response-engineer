---
id: APP-OB
title: Online Boutique - architecture notes
application: online-boutique
---
Google's Online Boutique demo: an e-commerce site of 11 microservices talking gRPC.

## Services and call paths
- **frontend** (user-facing, HTTP): calls adservice, cartservice, checkoutservice, currencyservice, productcatalogservice, recommendationservice, shippingservice.
- **checkoutservice**: orchestrates an order. It calls cartservice, productcatalogservice, currencyservice, shippingservice, paymentservice and emailservice.
- **recommendationservice** calls productcatalogservice.
- **cartservice** stores carts in **redis** (the only datastore).
- Leaf services: adservice, currencyservice, emailservice, paymentservice, productcatalogservice, shippingservice.

## Critical paths
- Browse: frontend -> productcatalogservice / currencyservice / recommendationservice / adservice.
- Checkout: frontend -> checkoutservice -> (cart, catalog, currency, shipping, payment, email).
A fault in a leaf such as currencyservice or productcatalogservice slows almost every page because the frontend calls it on every request.

## Telemetry notes
- In this dataset, only some services emit trace spans (frontend, checkout, currency, email, payment, productcatalog, recommendation). adservice, cartservice, shippingservice and redis are diagnosed from metrics and logs.
- paymentservice logs card details on every charge; these are redacted.
