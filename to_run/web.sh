#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT_DIR"

if [ ! -x .venv/bin/uvicorn ]; then
  echo "Missing .venv. Follow the setup steps in to_run/README.md first." >&2
  exit 1
fi

exec .venv/bin/uvicorn revolution_agent_space.main:app --app-dir src --reload --host 127.0.0.1 --port "${APP_PORT:-8001}"
