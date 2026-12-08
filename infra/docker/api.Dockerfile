FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /uvx /usr/local/bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:${PATH}"

COPY pyproject.toml uv.lock ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY packages/db/pyproject.toml packages/db/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/cli/pyproject.toml apps/cli/pyproject.toml

COPY packages/core packages/core
COPY packages/db packages/db
COPY apps/api apps/api
COPY apps/cli apps/cli

RUN uv sync --all-packages --locked

EXPOSE 8000
CMD ["uvicorn", "coverage_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
