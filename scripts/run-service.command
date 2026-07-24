#!/bin/zsh
set -euo pipefail

cd "${0:A:h}/.."
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

run_cli() {
  PYTHONPATH=src .venv/bin/python -m video_director.cli "$@"
}

run_cli migrate
run_cli worker &
worker_pid=$!

cleanup() {
  kill "$worker_pid" 2>/dev/null || true
  wait "$worker_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

run_cli web --host 127.0.0.1 --port 8765
