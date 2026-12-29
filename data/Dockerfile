# Image of the test data generator, used by "bash scripts/check.sh data". It has
# the libraries WeasyPrint needs and free fonts; the application image has neither.
FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        fonts-dejavu-core fonts-liberation libharfbuzz-subset0 libpango-1.0-0 \
        libpangoft2-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    SOURCE_DATE_EPOCH=1767225600 \
    UV_LINK_MODE=copy \
    PYTHONPATH=/app/backend:/app/data \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-workspace --package app --group documents

COPY backend/app backend/app
COPY backend/tests backend/tests
COPY data data
