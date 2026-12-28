# Document Approval AI

The plan is a platform where a purchasing analyst sends an invoice, a contract or a delivery sheet, sees what it says and whether it agrees with the ERP, the contract and the policies, and the right person decides with the evidence on screen.

**The document features are not built yet.** The planned design is in [docs/WORKING_PAGE.md](docs/WORKING_PAGE.md).

## What works today

- Login. A session lasts 8 hours.
- User administration by an administrator: create, edit, switch off and delete users, and set their passwords.
- Settings: profile, password and account deletion (not for administrators).
- Light, dark or system appearance.

## Start with Docker

You need Docker with Compose. From the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Then open <http://localhost:8000>. The port is `API_PORT` in `.env`.

The first administrator is created on the first start. The user is `FIRST_SUPERUSER` and the password is `FIRST_SUPERUSER_PASSWORD` in `.env`. Changing the password there later does not change an account that already exists.

The values in `.env.example` are public development values. Change them for any other use.

## Run the checks

Every check runs in Docker. On Windows you need only Docker and Git Bash.

```bash
bash scripts/check.sh all
```

To run one check, replace `all` with `lint`, `backend`, `web`, `e2e`, `client` or `secrets`.

## Origin and licence

This project started from FastAPI's official [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), under the MIT licence. See [LICENSE](LICENSE).
