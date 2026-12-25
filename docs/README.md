# Datadensity office documentation

| Document | What it answers | Update when |
|---|---|---|
| [progress.md](progress.md) | Where are we? What is built, what was tried by hand, what is next? | Something is finished, tried or found broken. |
| [setup.md](setup.md) | How do I create every credential, locally and in production? | An account, console step or deployment setting changes. |
| [testing.md](testing.md) | What do the automated tests cover? What do I check by hand? | A test or a feature is added. |
| [development.md](development.md) | How do I run and change the code? Which environment variables exist? | Commands, env vars or tooling change. |
| [architecture.md](architecture.md) | How is the code organised, and what are the rules? | Structure or conventions change. |
| [decisions.md](decisions.md) | Why is it built this way? | A choice is made that someone could later question. |
| [design-system.md](design-system.md) | How should the UI look? | Tokens or components change. |
| [security.md](security.md) | What is protected, how, and what risks remain? | A control changes or a review finds something. |
| [operations.md](operations.md) | Something is wrong in production: what do I do? | A procedure, alert or job changes. |
| [plan.md](plan.md) | The original product plan and its phases. | Scope changes (rare). |
| [help-book/build.py](help-book/build.py) | The help book for the business owner and their team (a PDF, `Datadensity-Office-Help-Book.pdf`). | A screen, button or workflow the owner uses changes. |

## Working process

1. **Pick work from [progress.md](progress.md)** ("Now" and "Open").
2. **Build it in the right layer** ([architecture.md](architecture.md)). No new top-level folders without a decision entry.
3. **Verify.** Backend: `uv run pytest`, `uv run ruff check .`. Frontend: `npm run typecheck`, `npm run lint`, `npm run build`. If it touches a real service, also the matching lines of the [manual checklist](testing.md#manual-checklist).
4. **Record.** Update `progress.md`. Add a `decisions.md` entry for any non-obvious choice, with the alternatives considered. Git history keeps the details of each change.
