FROM node:24.18.0-slim AS build
WORKDIR /app
RUN corepack enable
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY examples/ehrfire-web/package.json examples/ehrfire-web/package.json
COPY packages/ehrfire-js/package.json packages/ehrfire-js/package.json
RUN pnpm install --frozen-lockfile
COPY examples/ehrfire-web examples/ehrfire-web
ARG VITE_EHRFIRE_BRAND_NAME=EHRFire
RUN pnpm --filter ehrfire-web build

FROM caddy:2-alpine
COPY infra/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/examples/ehrfire-web/dist /srv
