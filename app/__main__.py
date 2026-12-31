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
    """Serve until told to stop. A sign-in and a public demo start it over, with no help from Docker."""
    while True:
        over = threading.Event()

        def end() -> None:
            over.set()
            server.should_exit = True

        # A page left hanging must not hold up the start after a sign-in.
        server = uvicorn.Server(uvicorn.Config(make_app(config, end), host=config.host, port=port,
                                               access_log=False, timeout_graceful_shutdown=5))
        if config.public_demo:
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
        if not config.public_demo:
            config = Config.load(config.path)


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

