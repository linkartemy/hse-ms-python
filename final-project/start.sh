#!/bin/sh
set -eu

alembic upgrade head
exec uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
