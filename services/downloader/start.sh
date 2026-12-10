#!/bin/bash
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1
cd /opt/downloader
python -c 'from downloader import app; assert app is not None'
exec python -m uvicorn downloader:app \
  --app-dir /opt/downloader \
  --host 0.0.0.0 \
  --port 8090 \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips '127.0.0.1'
