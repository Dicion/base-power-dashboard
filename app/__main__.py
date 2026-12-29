from __future__ import annotations

import argparse
import sqlite3
import sys

import uvicorn

from .config import Config, ConfigError, ensure_config
from .main import make_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Base Power dashboard")
    parser.add_argument("--config", default="config/config.toml")
    parser.add_argument("--port", type=int, help="override the port in the config")
    args = parser.parse_args()
    try:
        ensure_config(args.config)
        config = Config.load(args.config)
        app = make_app(config)
    except (ConfigError, ValueError) as exc:
        sys.exit(f"Cannot start: {exc}")
    except (PermissionError, sqlite3.OperationalError) as exc:
        sys.exit(f"Cannot start: the data folder cannot be used ({exc}). "
                 "Let the container write to it, and keep it on a local disk.")
    uvicorn.run(app, host=config.host, port=args.port or config.port,
                access_log=False)


if __name__ == "__main__":
    main()

