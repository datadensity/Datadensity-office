# Datadensity office

AI-powered finance operations copilot for startup founders. Invoices, bills and receipts arrive through the channels founders already use; Datadensity office extracts, validates and proposes the financial operation, and nothing is recorded until a person approves it.

## Repository

| Path | Contents |
|---|---|
| [backend/](backend/) | FastAPI service (Python 3.13, uv) |
| [frontend/](frontend/) | Next.js web app (TypeScript, Tailwind) |
| [render.yaml](render.yaml) | Production on Render's free plan: one container with the app and the API (no card, no domain) |
| [deploy/render/](deploy/render/) | The production image: web app and API in one container |
| [docs/](docs/) | Progress, setup, testing, architecture, decisions, operations |

## Quick start

```bash
cd backend && cp .env.example .env && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:create_app --factory --reload
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

Credentials first: [docs/setup.md](docs/setup.md) (Part A local, Part B production). Then open http://localhost:3000. Docker, checks and environment variables: [docs/development.md](docs/development.md).

## Status

All 12 phases of the plan are built and pass the automated tests. Most features have not yet been tried by hand against the real services: that is next ([docs/testing.md](docs/testing.md#manual-checklist)). Status: [docs/progress.md](docs/progress.md).
