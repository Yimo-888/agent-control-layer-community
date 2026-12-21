#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
uv run --locked python scripts/init_env.py
docker compose up -d --wait
uv run --locked --env-file .env python manage.py migrate --noinput
exec uv run --locked --env-file .env python -m examples.demo
