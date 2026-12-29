#!/usr/bin/env sh
# Build and (re)start the dashboard. Safe to run again after any change.
set -eu
cd "$(dirname "$0")/.."

NAME=base-power-dashboard
if [ ! -f config/config.toml ]; then
  ./scripts/setup.sh
fi
if [ -z "${PORT:-}" ] && [ -f .env ]; then
  PORT=$(sed -n 's/^PORT=\([0-9][0-9]*\).*/\1/p' .env | tail -n 1)
fi
PORT=${PORT:-8080}
PUID=$(id -u)
PGID=$(id -g)
export PORT PUID PGID

docker build -t "$NAME" .

# The container runs as you, so take over anything an older version made as root.
if [ -n "$(find data config ! -user "$PUID" -print | head -n 1)" ]; then
  docker run --rm --user 0 -v "$PWD/config:/c" -v "$PWD/data:/d" "$NAME" chown -R "$PUID:$PGID" /c /d
fi

if docker ps -a --format '{{.Names}}' | grep -Fxq "$NAME"; then
  docker rm -f "$NAME" >/dev/null
fi
docker run -d --name "$NAME" --restart unless-stopped --init \
  --user "$PUID:$PGID" -p "$PORT:8080" \
  -v "$PWD/config:/app/config" -v "$PWD/data:/app/data" "$NAME" >/dev/null

echo "Dashboard: http://localhost:$PORT"
for address in $(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^(192\.168|10)\.' || true); do
  echo "On your network: http://$address:$PORT"
done
