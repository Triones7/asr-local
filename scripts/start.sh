#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if ! docker info >/dev/null 2>&1; then
  echo "Docker engine is not running. Start Docker Desktop (WSL2 backend) first." >&2
  exit 1
fi

docker compose --env-file .env up -d "$@"
echo "Starting. Local UI: http://127.0.0.1:${STUDIO_PORT:-8081}"
echo "Remote access is opt-in. Read docs/EXPOSURE.md before exposing this service."
