# LedgerPilot

AI-powered finance operations copilot for startup founders. Invoices, bills and receipts arrive through the channels founders already use; LedgerPilot extracts, validates and proposes the financial operation, and nothing is recorded until a person approves it.

## Repository

| Path | Contents |
|---|---|
| [backend/](backend/) | FastAPI service (Python 3.13, uv) |
| [frontend/](frontend/) | Next.js web app (TypeScript, Tailwind) |
| [render.yaml](render.yaml) | Production backend on Render (API, Postgres, Key Value); the frontend deploys on Vercel |
| [deploy/](deploy/) | Alternative: everything on one server (Docker Compose, Caddy) |
| [docs/](docs/) | Plan, progress, decisions, architecture, design system, operations |

## Quick start

```bash
cd backend && cp .env.example .env && uv sync && uv run uvicorn app.main:create_app --factory --reload
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

Open http://localhost:3000. Docker, checks and environment variables: [docs/development.md](docs/development.md). Production: [docs/deployment-render-vercel.md](docs/deployment-render-vercel.md).

## Status

All 12 phases of the plan are built; the pilot is next ([docs/launch.md](docs/launch.md)). Status: [docs/progress.md](docs/progress.md).
