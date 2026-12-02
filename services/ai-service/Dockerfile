# syntax=docker/dockerfile:1.7
# InsureFlow ai-service — build context: repository root
#   docker build -f services/ai-service/Dockerfile -t insureflow/ai-service .

# ---------- build stage: compile wheels, no toolchain in the final image ----------
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY services/ai-service/requirements.txt .
COPY libs/common /build/libs/common
RUN pip wheel --wheel-dir /wheels -r requirements.txt ./libs/common

# ---------- runtime stage ----------
FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.title="insureflow-ai-service" \
      org.opencontainers.image.source="https://github.com/insureflow/insureflow-ai"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 SERVICE_NAME=ai-service
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app
WORKDIR /app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index /wheels/* && rm -rf /wheels
COPY --chown=app:app services/ai-service/app ./app
COPY --chown=app:app knowledge-base /app/knowledge-base
ENV KB_PATH=/app/knowledge-base
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live').status==200 else 1)"
# Graceful shutdown on SIGTERM (K8s preStop + terminationGracePeriodSeconds)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20"]
