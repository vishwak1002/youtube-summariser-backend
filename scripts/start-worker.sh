#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$ROOT/.venv"

cd "$ROOT"

if [ ! -d "$VENV" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.11 .venv
    uv pip install -e ".[dev]"
  else
    python3.11 -m venv .venv
    .venv/bin/pip install -U pip
    .venv/bin/pip install -e ".[dev]"
  fi
fi

if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

export YTS_CONFIG="${YTS_CONFIG:-$ROOT/config.yaml}"
if [ ! -f "$YTS_CONFIG" ]; then
  cp "$ROOT/config.example.yaml" "$YTS_CONFIG"
fi

export YTS_RUN_MODE="${YTS_RUN_MODE:-worker}"

if [ -z "${GEMINI_API_KEY:-}" ]; then
  echo "Warning: GEMINI_API_KEY is not set. Copy .env.example to .env and add your key." >&2
fi

if command -v uv >/dev/null 2>&1; then
  exec uv run ytsummariser-worker
else
  exec .venv/bin/ytsummariser-worker
fi
