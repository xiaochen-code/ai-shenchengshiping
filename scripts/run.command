#!/bin/zsh
set -euo pipefail
cd "${0:A:h}/.."
.venv/bin/video-director migrate
.venv/bin/video-director worker &
worker_pid=$!
cleanup() { kill "$worker_pid" 2>/dev/null || true; wait "$worker_pid" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
open "http://127.0.0.1:8765/products"
.venv/bin/video-director web
