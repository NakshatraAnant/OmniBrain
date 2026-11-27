# Isolated computation service: no secrets, read-only rootfs, non-root, no network egress (internal network only).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN useradd --create-home --uid 10002 sandbox
WORKDIR /srv
COPY apps/sandbox/requirements.txt ./
RUN pip install -r requirements.txt
COPY apps/sandbox/sandbox_service ./sandbox_service
USER sandbox
EXPOSE 8100
CMD ["python", "-m", "uvicorn", "sandbox_service.main:app", "--host", "0.0.0.0", "--port", "8100"]
