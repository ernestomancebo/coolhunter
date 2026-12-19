FROM python:3.15-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages/ packages/
RUN uv sync --locked --no-dev --package coolhunter-api --no-editable

FROM python:3.15-slim AS prod
RUN useradd --system --uid 10001 --create-home --home-dir /home/app app \
    && mkdir -p /app /data /models/hf \
    && chown app:app /data /models/hf
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/models/hf \
    COOLHUNTER_HOST=0.0.0.0 \
    COOLHUNTER_QUOTA_DB_PATH=/data/quota.db \
    COOLHUNTER_SEGMENTER_WEIGHTS=/app/weights/segmenter.pt \
    COOLHUNTER_PERSON_WEIGHTS=/app/weights/yolo11n-seg.pt
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["sh", "-c", "exec gunicorn -k uvicorn_worker.UvicornWorker -w ${WEB_CONCURRENCY:-1} -b 0.0.0.0:8000 --timeout 300 --graceful-timeout 30 coolhunter_api.entrypoints.main:app"]
