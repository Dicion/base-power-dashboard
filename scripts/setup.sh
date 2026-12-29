#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."

mkdir -p data config
chmod 700 config
if [ -f config/config.toml ]; then
  echo "Keeping the existing config/config.toml"
else
  cp config/config.example.toml config/config.toml
  chmod 600 config/config.toml
  echo "Created config/config.toml"
fi
echo "Next: ./scripts/login.sh to connect your Base account, then ./scripts/start.sh"
