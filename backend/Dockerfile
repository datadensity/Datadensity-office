# syntax=docker/dockerfile:1

# ---- base: runtime dependencies only ----------------------------------------
FROM python:3.13-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# ---- dev: adds test/lint tools; source is bind-mounted by compose -----------
FROM base AS dev
RUN uv sync --frozen
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# ---- prod: minimal, non-root ------------------------------------------------
FROM base AS prod
RUN useradd --create-home --uid 10001 app
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
USER app
EXPOSE 8000
# Which proxies may set X-Forwarded-For (the client address used for per-IP
# rate limits and logs). "*" is right only when the API is reachable solely
# through the load balancer; otherwise set it to the proxy's address range.
ENV FORWARDED_ALLOW_IPS="*"
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
