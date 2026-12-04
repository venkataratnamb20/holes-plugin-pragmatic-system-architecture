# ADR-0001: Split the monolith into orders, inventory and payments services

- Status: accepted
- Date: 2025-09-15

## Context

The original Fernleaf shop was one Express application. Before the spring season it struggled under
load, and two teams (checkout and warehouse) kept stepping on each other's code.

## Decision

Split the application into three services, `orders`, `inventory` and `payments`, each with its own
container and Kubernetes deployment, so that they can be scaled independently. To keep the migration
small, the services keep using the existing PostgreSQL database and share the domain types in a
`@fernleaf/models` package. Order placement stays a single synchronous request so that the customer
gets an immediate answer.

## Consequences

- Each service can be scaled with its own replica count.
- Changes to shared types are made once in `@fernleaf/models`.
- All services are released together from one pipeline to keep them compatible.
