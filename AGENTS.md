# Contributor guide

## Checks

Run from the repository root. They need only Docker, Git and Bash (Git Bash on Windows).

| Command | What it checks |
|---|---|
| `bash scripts/check.sh lint` | ruff, mypy, ty, Biome and the text checks |
| `bash scripts/check.sh backend` | migrations on an empty database, `alembic check`, pytest with at least 90% coverage |
| `bash scripts/check.sh web` | TypeScript and the production build |
| `bash scripts/check.sh e2e` | health route, front page and browser tests |
| `bash scripts/check.sh client` | the generated client and route tree are up to date |
| `bash scripts/check.sh data` | the committed test data matches what the generator writes, the same in two runs (it writes the data again when it does not), and the tests in `backend/tests/data` |
| `bash scripts/check.sh secrets` | secrets in the committed history |
| `bash scripts/check.sh all` | all of the above, stopping at the first failure |

The checks use their own Compose project and remove its containers and volumes at the end.

## Layout

| Path | Content |
|---|---|
| `backend/app` | FastAPI application, models and migrations |
| `backend/tests` | pytest tests |
| `frontend/src` | React application |
| `frontend/tests` | Playwright tests |
| `data/recordings` | recorded model answers and saved vectors, see [docs/DATA.md](docs/DATA.md) |
| `scripts` | the check script and its helpers |
| `compose.yml`, `compose.override.yml` | services; the override holds the development settings |
| `.github/workflows/ci.yml` | continuous integration |
| `.agents/skills` | FastAPI, SQLModel and library-skills guidance |
| `docs` | design and tools |

## Rules

- Make small commits.
- Never edit `frontend/src/client`, `frontend/src/components/ui` or `frontend/src/routeTree.gen.ts` by hand. `bash scripts/check.sh client` regenerates the client and the route tree; it exits with an error when it had to change them.
- A change to a database model needs a migration.
- Never add `.env` to Git. A new setting goes into `.env.example` with an invented development value.
- Money is decimal: never use `float`.
- Use fictitious data only. No real company or person.
- Keep the skills in `.agents/skills/` in step with the locked package versions. They are real copies, not links: after an upgrade, refresh them with library-skills 0.0.23 and `--copy`.

## Documents

- [docs/WORKING_PAGE.md](docs/WORKING_PAGE.md): the planned product, its rules and shared contracts.
- [docs/TOOLS.md](docs/TOOLS.md): tools in use, planned, later and rejected.
