FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json tsconfig.base.json ./
COPY common ./common
COPY services/payments ./services/payments
RUN npm ci && npm run build -w @fernleaf/models -w @fernleaf/payments

FROM node:20-alpine
WORKDIR /app
COPY --from=build /app /app
USER node
CMD ["node", "services/payments/dist/server.js"]
