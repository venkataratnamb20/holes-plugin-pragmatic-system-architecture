FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json tsconfig.base.json ./
COPY common ./common
COPY services/inventory ./services/inventory
RUN npm ci && npm run build -w @fernleaf/models -w @fernleaf/inventory

FROM node:20-alpine
WORKDIR /app
COPY --from=build /app /app
USER node
CMD ["node", "services/inventory/dist/server.js"]
