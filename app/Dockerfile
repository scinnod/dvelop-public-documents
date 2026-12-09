FROM python:3.13-slim-trixie AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
COPY requirements.txt /tmp/requirements.txt
# --require-hashes: only the exact, hash-verified artefacts from requirements.txt can be installed.
RUN /opt/venv/bin/pip install --require-hashes --only-binary=:all: -r /tmp/requirements.txt


FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

# Unprivileged user; /data (SQLite) and /secrets are the only writable locations.
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app \
    && mkdir /data /secrets /branding \
    && chown app:app /data /secrets

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
# Application code is owned by root and therefore read-only for the app user.
COPY . /app

# Static files are collected at build time; the dummy settings are never used at runtime.
RUN SECRET_KEY=build-only ALLOWED_HOSTS=localhost DMS_BASE_URL=https://dms.invalid \
    DMS_REPOSITORY_ID=00000000-0000-0000-0000-000000000000 DMS_API_KEY=build-only \
    python manage.py collectstatic --noinput \
    && chmod +x /app/entrypoint.sh

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=6s --start-period=20s --retries=3 CMD ["python", "/app/healthcheck.py"]
ENTRYPOINT ["/app/entrypoint.sh"]
