#!/bin/bash
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1
cd /opt/splitter
python -c 'from splitter import app; assert app is not None'
exec python -m uvicorn splitter:app \
  --app-dir /opt/splitter \
  --host 0.0.0.0 \
  --port 8080 \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips '127.0.0.1'
