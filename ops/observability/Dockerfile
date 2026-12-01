FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /bin/uv
ARG APP_DIR
WORKDIR /app
COPY ${APP_DIR}/pyproject.toml ${APP_DIR}/uv.lock ${APP_DIR}/README.md ./
RUN uv sync --frozen --no-dev --no-install-project && uv pip install --python .venv/bin/python opentelemetry-sdk==1.38.0 opentelemetry-exporter-otlp-proto-http==1.38.0 opentelemetry-instrumentation-fastapi==0.59b0 prometheus-client==0.23.1
COPY ${APP_DIR}/*.py ./
COPY ops/observability/review_telemetry.py ./
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 65532:65532
