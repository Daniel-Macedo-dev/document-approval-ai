FROM oven/bun:1.5.0 AS frontend-source

WORKDIR /app

COPY package.json bun.lock /app/
COPY frontend/package.json /app/frontend/

RUN bun ci

COPY ./frontend /app/frontend

WORKDIR /app/frontend


FROM frontend-source AS frontend-build

RUN bun run build


FROM python:3.14 AS python-deps

ENV PYTHONUNBUFFERED=1

# Install uv
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#installing-uv
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

# Compile bytecode
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#compiling-bytecode
ENV UV_COMPILE_BYTECODE=1

# uv Cache
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#caching
ENV UV_LINK_MODE=copy

WORKDIR /app/

# Place executables in the environment at the front of the path
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#using-the-environment
ENV PATH="/app/.venv/bin:$PATH"

# Install dependencies
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#intermediate-layers
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-workspace --package app


# Development tools and a copy of all sources, used by scripts/check.sh
FROM python-deps AS check

COPY . /app

# A placeholder page: the app serves this directory, and the real web build
# would stop the client check from running while the client is out of date
RUN mkdir -p backend/app/frontend \
    && echo '<div id="root"></div>' > backend/app/frontend/index.html

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --package app

WORKDIR /app/backend/


# Production image (last stage, built by default)
FROM python-deps AS app

COPY ./backend/scripts /app/backend/scripts

COPY ./backend/pyproject.toml ./backend/alembic.ini /app/backend/

COPY ./backend/app /app/backend/app

# Read by app/initial_data.py
COPY ./docs/policies /app/docs/policies

# What the models answered, for MODEL_MODE=recorded
COPY ./data/recordings /app/data/recordings

COPY --from=frontend-build /app/backend/app/frontend /app/backend/app/frontend

# Sync the project
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#intermediate-layers
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --package app

WORKDIR /app/backend/

CMD ["fastapi", "run", "--workers", "4"]
