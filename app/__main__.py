from __future__ import annotations

import argparse
import sqlite3
import sys
import threading

import uvicorn

from .config import Config, ConfigError, ensure_config
from .main import make_app


# A public demo starts over this often, so that its made-up day stays recent.
DEMO_LASTS = 12 * 3600


def run(config: Config, port: int, demo_lasts: float = DEMO_LASTS) -> None:
    while True:
        server = uvicorn.Server(uvicorn.Config(make_app(config), host=config.host, port=port, access_log=False))
        over = threading.Event()
        if config.public_demo:
            def end() -> None:
                over.set()
                server.should_exit = True

            timer = threading.Timer(demo_lasts, end)
            timer.daemon = True
            timer.start()
        try:
            server.run()
        except KeyboardInterrupt:
            return
        if not over.is_set():
            if not server.started:
                sys.exit(3)
            return


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Base Power dashboard")
    parser.add_argument("--config", default="config/config.toml")
    parser.add_argument("--port", type=int, help="override the port in the config")
    args = parser.parse_args()
    try:
        ensure_config(args.config)
        config = Config.load(args.config)
        run(config, args.port or config.port)
    except (ConfigError, ValueError) as exc:
        sys.exit(f"Cannot start: {exc}")
    except (PermissionError, sqlite3.OperationalError) as exc:
        sys.exit(f"Cannot start: the data folder cannot be used ({exc}). "
                 "Let the container write to it, and keep it on a local disk.")


if __name__ == "__main__":
    main()

