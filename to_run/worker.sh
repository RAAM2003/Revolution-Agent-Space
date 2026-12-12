#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT_DIR"

if [ ! -x .venv/bin/celery ]; then
  echo "Missing .venv. Follow the setup steps in to_run/README.md first." >&2
  exit 1
fi

exec .venv/bin/celery -A revolution_agent_space.core.queue.celery worker --loglevel=info
