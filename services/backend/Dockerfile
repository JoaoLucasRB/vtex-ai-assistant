FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN .venv/bin/python -m playwright install --with-deps chromium --only-shell && chmod -R a+rX /opt/playwright
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
COPY logging.json ./
RUN uv sync --frozen --no-dev && useradd -m catalog && mkdir /backups && chown catalog /backups
USER catalog
ENV PATH="/app/.venv/bin:$PATH"
CMD ["uvicorn", "catalog_ai.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-config", "logging.json", "--no-access-log"]
