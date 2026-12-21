FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev

COPY alembic.ini ./
COPY apps/__init__.py ./apps/__init__.py
COPY apps/api/__init__.py ./apps/api/__init__.py
COPY apps/api/app ./apps/api/app
COPY apps/api/alembic ./apps/api/alembic

RUN useradd --create-home --uid 1000 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 10000

CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && uv run --no-sync uvicorn apps.api.app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
