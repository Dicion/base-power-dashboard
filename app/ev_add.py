"""Enter a charge from before the dashboard was watching.

    python -m app.ev_add 2026-11-03 40                      about 40 kWh some time that day
    python -m app.ev_add 2026-11-07T22:00 2026-11-08T02:30 30      a known start and end
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta

from .config import Config
from .database import Database
from .ev import EVLog
from .reports import Reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("when", nargs="+", help="a day, or a start and an end time (local time)")
    parser.add_argument("kwh", type=float)
    parser.add_argument("--config", default="config/config.toml")
    args = parser.parse_args()

    config = Config.load(args.config)
    db = Database(config.path.parent.parent / config.database_path)
    reports = Reports(db, config)
    if len(args.when) == 1:
        day = date.fromisoformat(args.when[0])
        start, end = reports.midnight(day), reports.midnight(day + timedelta(days=1))
    elif len(args.when) == 2:
        start, end = (
            int(datetime.fromisoformat(w).replace(tzinfo=reports.tz).timestamp()) for w in args.when
        )
    else:
        parser.error("give a day, or a start and an end")
    if end <= start or not 0 < args.kwh <= 300:
        parser.error("the end must be after the start, and the energy between 0 and 300 kWh")
    try:
        EVLog(db).add_past(start, end, args.kwh, estimated=len(args.when) == 1)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Added {args.kwh:g} kWh")


if __name__ == "__main__":
    main()
