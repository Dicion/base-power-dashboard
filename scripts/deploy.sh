#!/usr/bin/env sh
# Send this copy of the code to the machine that runs the dashboard, and restart it.
# Its settings, login and history are never touched.
#   ./scripts/deploy.sh user@host
set -eu
cd "$(dirname "$0")/.."

if [ $# -ne 1 ]; then
  echo "Usage: ./scripts/deploy.sh user@host" >&2
  exit 1
fi
rsync -a --delete \
  --include /config/ --include /config/config.example.toml --exclude '/config/*' \
  --exclude /data --exclude /.env --exclude /.venv \
  --exclude .pytest_cache --exclude __pycache__ --exclude '*.egg-info' \
  ./ "$1:/opt/base-power-dashboard/"
ssh "$1" /opt/base-power-dashboard/scripts/start.sh
