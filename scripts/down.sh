#!/usr/bin/env bash
# Stop what make up started: whatever listens on the website, Superset and Cube ports.
set -uo pipefail
for entry in website:3000 superset:8088 cube:4000 cube-sql:15432; do
  name=${entry%%:*}; port=${entry##*:}
  pids=$(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null || true)
  if [ -n "$pids" ]; then kill $pids && echo "  stopped $name (port $port)"; fi
done
