# syntax=docker/dockerfile:1

# ---- deps --------------------------------------------------------------------
FROM node:24-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# ---- dev: source is bind-mounted by compose ---------------------------------
FROM deps AS dev
ENV NEXT_TELEMETRY_DISABLED=1 WATCHPACK_POLLING=true
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]

# ---- build -------------------------------------------------------------------
FROM deps AS build
# Public values are inlined into the client bundle at build time. The default
# "/api/v1" makes this app forward API calls to API_INTERNAL_HOSTPORT (Render, D-041);
# docker compose passes the API's own address instead.
ARG NEXT_PUBLIC_API_URL=/api/v1
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL NEXT_TELEMETRY_DISABLED=1
COPY . .
RUN npm run build

# ---- prod: standalone server, non-root --------------------------------------
FROM node:24-alpine AS prod
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
RUN addgroup -S app && adduser -S app -G app
COPY --from=build --chown=app:app /app/.next/standalone ./
COPY --from=build --chown=app:app /app/.next/static ./.next/static
COPY --from=build --chown=app:app /app/public ./public
USER app
EXPOSE 3000
CMD ["node", "server.js"]
