# syntax=docker/dockerfile:1
# One image with the web app and the API, for Render's free plan (D-042).
# Build from the repository root:  docker build -f deploy/render/Dockerfile .
#
# Next.js listens on $PORT (public) and forwards /api/v1/* to the API on
# 127.0.0.1:8000 (frontend/src/app/api/v1/[...path]/route.ts). Both stages use
# Debian bookworm so native modules built for the frontend run in the final image.

# ---- web app -------------------------------------------------------------------
FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV NEXT_PUBLIC_API_URL=/api/v1 NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# ---- API dependencies ----------------------------------------------------------
FROM python:3.13-slim-bookworm AS api
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

# ---- final -----------------------------------------------------------------------
FROM python:3.13-slim-bookworm
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=api /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    API_INTERNAL_URL=http://127.0.0.1:8000 \
    # Only the web app (on this machine) may set X-Forwarded-For for the API.
    FORWARDED_ALLOW_IPS=127.0.0.1
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY backend/app ./app
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY --from=web --chown=app:app /web/.next/standalone /web
COPY --from=web --chown=app:app /web/.next/static /web/.next/static
COPY --from=web --chown=app:app /web/public /web/public
COPY deploy/render/start.sh /start.sh
USER app
EXPOSE 10000
CMD ["bash", "/start.sh"]
