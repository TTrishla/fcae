#!/usr/bin/env bash
# Start everything the FCAE website needs, in the background, then open it in the browser:
# Cube (semantic model, SQL API on 15432), Superset (8088) and the website (3000).
# Logs go to .run/<name>.log. Stop everything with: make down
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .run

start() {
  local name=$1 port=$2; shift 2
  if nc -z 127.0.0.1 "$port" 2>/dev/null; then echo "  $name already running (port $port)"; return; fi
  nohup "$@" > ".run/$name.log" 2>&1 &
  for _ in $(seq 1 180); do
    if nc -z 127.0.0.1 "$port" 2>/dev/null; then echo "  $name started (port $port)"; return; fi
    sleep 1
  done
  echo "  $name did not start, see .run/$name.log" >&2
  exit 1
}

echo "Starting FCAE:"
start cube 15432 make semantic
start superset 8088 make superset
start website 3000 make website
echo "Website: http://localhost:3000"
if command -v open >/dev/null; then open http://localhost:3000; elif command -v xdg-open >/dev/null; then xdg-open http://localhost:3000; fi
