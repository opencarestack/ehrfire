FROM node:24.18.0-slim AS build
WORKDIR /app
RUN corepack enable
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/ehrfire-web/package.json apps/ehrfire-web/package.json
COPY packages/ehrfire-client/package.json packages/ehrfire-client/package.json
RUN pnpm install --frozen-lockfile
COPY apps/ehrfire-web apps/ehrfire-web
ARG VITE_EHRFIRE_BRAND_NAME=EHRFire
RUN pnpm --filter ehrfire-web build

FROM caddy:2-alpine
COPY infra/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/apps/ehrfire-web/dist /srv
