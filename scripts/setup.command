#!/bin/zsh
set -euo pipefail
cd "${0:A:h}/.."
if ! command -v python3.12 >/dev/null 2>&1; then
  echo "Python 3.12 is required. Install it with: brew install python@3.12"
  exit 1
fi
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -e '.[dev]'
chmod 600 .env 2>/dev/null || true
echo "Setup complete."
