#!/usr/bin/env bash
set -o errexit

python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_demo --if-empty

# Start a single-process Celery worker against Upstash Redis inside Render's 512MB tier
celery -A config worker --pool=solo --concurrency=1 -l info &

exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers 2 \
  --threads 4 \
  --timeout 60