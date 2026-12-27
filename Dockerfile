# Multi-stage, non-root Dockerfile for Render (Free Docker) and GCP Cloud Run
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml README.md cli.py ./
COPY app ./app

RUN pip install --upgrade pip && \
    pip install .


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/tmp \
    AGD_DEFAULT_OUTPUT_DIR=/tmp/agd-artifacts \
    PORT=8000

WORKDIR /app

RUN groupadd --system --gid 10001 agd && \
    useradd --system --uid 10001 --gid 10001 --home-dir /tmp --shell /usr/sbin/nologin agd && \
    mkdir -p /tmp/agd-artifacts && \
    chown -R agd:agd /tmp/agd-artifacts

COPY --from=builder /opt/venv /opt/venv
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY app ./app
COPY cli.py ./cli.py
COPY scripts/entrypoint.sh ./scripts/entrypoint.sh

RUN chmod 0755 /app/scripts/entrypoint.sh

USER agd

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=4).read()" || exit 1

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
