# Configuration

All settings are in `config/config.toml`. The template,
`config/config.example.toml`, explains each one. Start the dashboard again after a
change: `scripts/start.sh`, `scripts\start.cmd` on Windows, or restart the container.

The only setting outside that file is the port, because Docker needs it before
the program starts: copy `.env.example` to `.env` and change `PORT`.

## Settings without the file

On a NAS, or anywhere the file is hard to reach, set these in the compose file under
`environment`, or with `-e` in `docker run`. One that is set wins over `config.toml`. One
that is blank or missing is ignored. The container's log lists the ones in use.

`scripts/start.sh` does not read these. If you use the scripts, change `config.toml`.

| Name | In `config.toml` | Example |
|---|---|---|
| `SITE_NAME` | `site_name` | `My house` |
| `THEME` | `theme` | `dark` |
| `TIMEZONE` | `timezone` | `America/Chicago` |
| `IDLE_RETURN_SECONDS` | `idle_return_seconds` | `180` |
| `POLL_INTERVAL_SECONDS` | `poll_interval_seconds` | `60` |
| `HISTORY_RETENTION_DAYS` | `history_retention_days` | `365` |
| `VOLTAGE_LOW`, `VOLTAGE_HIGH` | `voltage_low`, `voltage_high` | `228` |
| `BATTERY_CAPACITY_KWH` | `capacity_kwh` | `39.2` |
| `OPENEVSE_ENABLED` | `enabled` under `[openevse]` | `true` |
| `OPENEVSE_ADDRESS` | `address` | `192.168.1.50` |
| `OPENEVSE_USERNAME`, `OPENEVSE_PASSWORD` | `username`, `password` | |
| `OPENEVSE_ALLOW_CONTROL` | `allow_control` | `true` |
| `OPENEVSE_MILES_PER_KWH` | `miles_per_kwh` | `2.5, 3.5` |

Two things are set elsewhere. Sign in with `python -m app.login` in the container's
terminal, because Base replaces the login from time to time and the dashboard has to save
the new one. Pausing the car during an outage is the switch on the System page.

## Login

The login script, or `python -m app.login` inside the container, asks for your account email, Base emails a code, and you
type it in. With more than one home on the account, it asks which. It saves:

| Key | What it is |
|---|---|
| `client_token` | Long-lived login. Base may replace it; the dashboard saves the new one |
| `session_id` | Which session to renew |
| `address_id` | Which home to show |

If the dashboard says the sign-in has ended, sign in and start it again.
Accounts that only use Google or Apple sign-in may not be offered a code.

## Logo

The Base logo is their trademark, so it is not in this repository. Put any SVG
at `config/logo.svg` to show it at the top left. White on transparent looks
right. Without one, the word "Base" is shown.

## Car charger

For an OpenEVSE charger on your network, set these under `[openevse]`:

| Key | What it does |
|---|---|
| `enabled` | `true` turns on the EV page and the EV color in every graph. `false` hides all of it |
| `address` | The charger's IP address. Reserve it in your router |
| `username`, `password` | Only if you set a password on the charger's own page |
| `allow_control` | `true` adds pause, resume, current and energy limit buttons |
| `pause_on_battery` | `true` pauses the car during an outage. The switch on the System page changes this line. Needs `allow_control` |
| `miles_per_kwh` | Optional. One number, or a low and a high when different cars use it |

From then on "House" means everything except the car, and the two add up to what
Base reports. The car's cost uses Base's price for the hours it charged in.

Charging is recorded from the day you turn this on. To enter an earlier charge,
give a day, or a start and an end, and the kWh:

```bash
docker exec base-power-dashboard python -m app.ev_add 2026-11-03 40
docker exec base-power-dashboard python -m app.ev_add 2026-11-07T22:00 2026-11-08T02:30 30
```

### Pausing the car during an outage

With `pause_on_battery` on, the car is paused when Base reports the house has gone
to battery, and resumed once the grid has been back for 2 minutes.

- It takes up to about a minute and a half to notice.
- It only ends pauses it made. A car you paused yourself stays paused.
- "Charge anyway" on the EV page overrules it until the grid is back.
- **It needs your internet connection**, because the news that the grid is down
  comes from Base's cloud. If the internet goes down with the grid, it cannot act.
  If the internet goes down later, the car stays as it was.
- If the dashboard is off when the grid returns, the car stays paused until the
  dashboard is back, you resume it, or it is unplugged.

## Voltage band

`voltage_low` and `voltage_high` decide what counts as a voltage problem. The
defaults, 228 and 252, are 5% either side of 240 V.
