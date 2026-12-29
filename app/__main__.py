from __future__ import annotations

import argparse

import uvicorn

from .config import Config
from .main import make_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Base Power dashboard")
    parser.add_argument("--config", default="config/config.toml")
    parser.add_argument("--port", type=int, help="override the port in the config")
    args = parser.parse_args()
    config = Config.load(args.config)
    uvicorn.run(make_app(config), host=config.host, port=args.port or config.port,
                access_log=False)


if __name__ == "__main__":
    main()

