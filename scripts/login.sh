#!/usr/bin/env sh
# Sign in to Base with an emailed code. Runs in Docker, so nothing else is needed.
set -eu
cd "$(dirname "$0")/.."

[ -f config/config.toml ] || ./scripts/setup.sh
docker build -q -t base-power-dashboard . >/dev/null
exec docker run --rm -it --user "$(id -u):$(id -g)" -v "$PWD/config:/app/config" \
  base-power-dashboard python -m app.login --config /app/config/config.toml
