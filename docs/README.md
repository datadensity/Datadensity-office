# LedgerPilot documentation

How the project is tracked. Read this first.

| Document | What it answers | Update when |
|---|---|---|
| [plan.md](plan.md) | What are we building, and in what order? | Scope changes (rare). |
| [progress.md](progress.md) | Where are we? What is done, what is next? | A task is finished or started. |
| [worklog.md](worklog.md) | What happened in each working session? | End of every session. |
| [decisions.md](decisions.md) | Why is it built this way? | A choice is made that someone could later question. |
| [architecture.md](architecture.md) | How is the code organised, and what are the rules? | Structure or conventions change. |
| [design-system.md](design-system.md) | How should the UI look? | Tokens or components change. |
| [development.md](development.md) | How do I run, test and deploy it? | Commands, env vars or tooling change. |
| [testing.md](testing.md) | What do the tests cover, and how are they built? | A test file or a kind of test is added. |
| [security.md](security.md) | What is protected, how, and what risks remain? | A control changes or a review finds something. |
| [operations.md](operations.md) | Something is wrong in production: what do I do? | A procedure, alert or job changes. |
| [production-readiness.md](production-readiness.md) | Can we go live? | Before each launch; when a deployment item is added. |
| [deployment-render.md](deployment-render.md) | How is production deployed (Render free + Supabase, no card), and run day to day? | `render.yaml`, `deploy/render/` or a provider step changes. |
| [deployment.md](deployment.md) | The one-server alternative (Docker Compose + Caddy). | `deploy/` changes. |
| [launch.md](launch.md) | Launch criteria, go-live steps, how the pilot runs. | Criteria are met; the pilot plan changes. |
| [setup/](setup/) | One-time manual setup outside the code (e.g. [Google Cloud](setup/google-cloud.md)). | An external account or console step changes. |

## Working process

1. **Pick work from [progress.md](progress.md).** Work in phase order (plan §7). Mark the task `in progress`.
2. **Build it in the right layer** (see [architecture.md](architecture.md)). No new top-level folders without a decision entry.
3. **Verify.** Backend: `uv run pytest` and `uv run ruff check .`. Frontend: `npm run typecheck`, `npm run lint`, `npm run build`.
4. **Record.**
   - Tick the task in `progress.md`.
   - Add a dated entry to `worklog.md`: what changed, what was verified, what is open.
   - Add an entry to `decisions.md` for any non-obvious choice, with the alternatives considered.
5. **A phase is done** only when every deliverable in `progress.md` is ticked and its verification has passed.
