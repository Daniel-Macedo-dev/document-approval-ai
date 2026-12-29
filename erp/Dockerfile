# The ERP server. The same locked install as backend/Dockerfile.
FROM python:3.14

ENV PYTHONUNBUFFERED=1
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

WORKDIR /app/
ENV PATH="/app/.venv/bin:$PATH"

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-workspace --package app

COPY ./erp /app/erp

# Loaded into the ERP's tables at start
COPY ./data/reference /app/data/reference

CMD ["python", "-m", "erp.server"]
