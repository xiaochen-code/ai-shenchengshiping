#!/bin/zsh
set -euo pipefail
cd "${0:A:h}/.."

web_host="127.0.0.1"
web_port="8765"
if [[ "${1:-}" == "--lan" ]]; then
  web_host="0.0.0.0"
fi

run_cli() {
  PYTHONPATH=src .venv/bin/python -m video_director.cli "$@"
}

run_cli migrate
run_cli worker &
worker_pid=$!
cleanup() { kill "$worker_pid" 2>/dev/null || true; wait "$worker_pid" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
open "http://127.0.0.1:${web_port}/products"

if [[ "$web_host" == "0.0.0.0" ]]; then
  lan_ip="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
  print "局域网模式已开启。此网络中的设备可以访问并操作工作台。"
  if [[ -n "$lan_ip" ]]; then
    print "访问地址：http://${lan_ip}:${web_port}/products"
  else
    print "请使用这台 Mac 的局域网 IP：${web_port}/products"
  fi
fi

run_cli web --host "$web_host" --port "$web_port"
