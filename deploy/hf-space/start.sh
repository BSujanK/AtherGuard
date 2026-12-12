#!/usr/bin/env bash
# Fetch the data, refresh it every 30 minutes in the background, and serve the dashboard on the Space's port.
set -euo pipefail
python /app/space/sync.py
(while true; do sleep 1800; python /app/space/sync.py || echo "sync failed; keeping the data already here"; done) &
exec uvicorn aetherguard.serve.api:app --host 0.0.0.0 --port 7860
