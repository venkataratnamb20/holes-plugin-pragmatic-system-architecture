# Fernleaf platform

Backend of Fernleaf, an online plant nursery that ships houseplants and garden plants across the
country. Three services live in this repository:

| Service | Port | Responsibility |
|---|---|---|
| `services/orders` | 3000 | Checkout, order history, cancellation. Public API behind the ingress. |
| `services/inventory` | 3001 | Product catalogue, stock levels, stock reservations. |
| `services/payments` | 3002 | Card authorisation through our payment gateway, payment webhooks. |

`common/models` (`@fernleaf/models`) holds the domain types and the database pool shared by all
services. All services use the same PostgreSQL database; migrations are in `db/migrations`.

## Local development

```bash
cp .env.example .env
docker compose up --build
npm run migrate
```

## Deployment

Every push to `main` builds the three images and deploys them together to the production cluster
(`.github/workflows/deploy.yml`). Kubernetes manifests are in `k8s/`.
