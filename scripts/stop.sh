#!/usr/bin/env sh
# Stop the dashboard. History and settings stay in data/ and config/.
set -eu
docker rm -f base-power-dashboard >/dev/null
echo "Stopped. Start it again with ./scripts/start.sh"
