# API / worker / bridge-gateway / migrate image (modular monolith; one image, different commands).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 omnibrain
WORKDIR /app
COPY requirements.linux.lock ./requirements.lock
RUN pip install --no-deps -r requirements.lock
COPY packages ./packages
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY apps/bridge ./apps/bridge
COPY config ./config
COPY infra/db ./infra/db
COPY evals ./evals
COPY knowledge ./knowledge
COPY scripts ./scripts
COPY pyproject.toml ./
ENV PYTHONPATH=/app/packages/core:/app/packages/orchestrator:/app/packages/specialists:/app/packages/retrieval:/app/packages/memory:/app/packages/tools:/app/packages/policy:/app/packages/models:/app/packages/workflows:/app/packages/evals:/app/packages/observability:/app/apps/api:/app/apps/worker:/app/apps/bridge
RUN mkdir -p /app/data && chown -R omnibrain /app/data
USER omnibrain
EXPOSE 8000
CMD ["python", "-m", "omnibrain_api.serve"]
