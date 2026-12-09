#!/bin/sh
# Container entrypoint: prepare secrets and database, then start gunicorn.
set -eu

# Files created here must never be readable by other users.
umask 077

KEY_FILE="${SECRET_KEY_FILE:-/secrets/django_secret_key}"
if [ -z "${SECRET_KEY:-}" ] && [ ! -s "$KEY_FILE" ]; then
    echo "entrypoint: generating Django secret key at $KEY_FILE"
    python -c 'import secrets; print(secrets.token_urlsafe(64))' > "$KEY_FILE"
fi

python manage.py check
python manage.py migrate --noinput

# One process with several threads: the rate limiter and the DMS session are
# kept in process memory, so they must not be split across workers.
exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --worker-class gthread \
    --workers 1 \
    --threads "${GUNICORN_THREADS:-16}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --graceful-timeout 30 \
    --worker-tmp-dir /dev/shm \
    --no-control-socket \
    --access-logfile - \
    --access-logformat '%(t)s "%(m)s %(U)s" %(s)s %(B)s %(L)ss'
