FROM python:3.12.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[test]"

COPY alembic.ini ./
COPY migrations ./migrations
COPY seed ./seed
COPY tests ./tests
COPY openapi.yaml ./

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

CMD ["uvicorn", "listing_moderation.main:app", "--host", "0.0.0.0", "--port", "8080"]

