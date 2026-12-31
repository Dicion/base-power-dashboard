# Base Power Dashboard

A local web dashboard for a [Base Power](https://www.basepowercompany.com/) home
battery. It runs in one small container, keeps its own history, and works on a
wall tablet, a phone or a desktop. Home Assistant is not needed.

### [Try the demo](https://base-power-dashboard-demo.onrender.com)

Made-up data, and nothing to install. It sleeps when nobody is looking, so it **may take a
minute to wake up**.

It can show what your [car charger](#car-chargers) uses, apart from the house.

It can also tell [IFTTT](docs/CONFIGURATION.md#ifttt) when the house goes on battery and when
the grid is back, to send you a message, switch things off, or anything else IFTTT can do.

Unofficial, and not affiliated with Base Power. It reads the same cloud service
the Base phone app uses, which is undocumented and could change.

[![The overview page](images/01-overview.png)](https://base-power-dashboard-demo.onrender.com)

| | |
|---|---|
| ![Power over 24 hours](images/02-power.png) | ![Car charging](images/06-ev.png) |
| ![Monthly report](images/08-reports-month.png) | ![Dark mode](images/11-overview-dark.png) |
| ![Voltage and outages](images/04-grid.png) | ![Settings](images/19-settings.png) |

<sub>Demo data. More in [images](images).</sub>

## Start

You need [Docker](https://docs.docker.com/get-started/get-docker/) and nothing else, on
Windows, Linux, a Mac, a Raspberry Pi or a NAS. The first page asks you to sign in to Base,
or lets you look around with demo data first.

**New to this? [Installing](docs/INSTALL.md) goes through every step for your system**,
from installing Docker to opening it on your phone.

### With the code

Clone it, or use the green Code button and Download ZIP:

```bash
git clone https://github.com/Dicion/base-power-dashboard.git
cd base-power-dashboard
```

| On | To start it |
|---|---|
| Windows | Double-click `scripts\start.cmd` |
| Linux, Mac | `./scripts/start.sh` |

### With the ready-made image

**On Unraid**, look for `Base Power` in the **Apps** tab. See [Unraid](docs/INSTALL.md#unraid).

**On TrueNAS**, look for `Base Power Dashboard` under **Apps**, **Discover Apps**. See
[TrueNAS](docs/INSTALL.md#truenas).

For another NAS, Portainer, or anywhere you would rather not download the code. Paste
[compose.nas.yaml](compose.nas.yaml) into your Docker app, or in an empty folder:

```bash
docker pull ghcr.io/dicion/base-power-dashboard:latest
docker run -d --name base-power-dashboard --restart unless-stopped -p 8080:8080 -v "${PWD}/config:/app/config" -v "${PWD}/data:/app/data" ghcr.io/dicion/base-power-dashboard:latest
```

### Then

Open <http://localhost:8080> and enter the email address of your Base account. Base emails you a
code, and that is all it takes. The common
settings are under System, then Settings. The rest are in `config/config.toml`, or in the compose file on a NAS: see
[Configuration](docs/CONFIGURATION.md).

## Pages

| Page | What it answers |
|---|---|
| Overview | Is everything all right? One screen, every tile opens its page |
| Power | What the house, grid and battery are doing, now and over time |
| Battery | Charge, backup time, energy in and out |
| Grid | Voltage, and a log of every switch to battery and back |
| Energy | Use and cost by day and hour, this bill, your plan |
| EV | Charging now, past charges, cost, controls. Only with a charger set up |
| Events | Everything notable, filterable |
| Reports | Day, week, month or year, with spreadsheet downloads and printing |
| System | Is the data fresh, what hardware is there, and the settings |

Landscape screens from 900 by 520 up never scroll as a whole. Below about 750 high, a side
panel may scroll on its own. Phones and portrait tablets scroll normally.

It goes easy on Base: once a minute while someone is looking, every four minutes otherwise.
Both can be changed on the Settings page. For a screen that is always on, turn on
[slow mode](docs/CONFIGURATION.md#polling-rate) there.

## Car chargers

Optional. Choose yours from a list on the Settings page.

| Charger | Works? | It can |
|---|---|---|
| [OpenEVSE](https://www.openevse.com/) | Yes, tested | Show, pause, lower the current, set a limit |
| Wallbox Pulsar Plus, Pulsar Pro and others | Connects to real ones. A charge has not been seen yet | Show, and pause (untested) |
| Tesla Wall Connector, Gen 3 | Untested | Show |
| Grizzl-E Connect and Ultimate | Untested | Show, and pause |
| Emporia | Untested | Show, and pause |

Any that can pause can also do it by itself in an outage, to save the battery.

Have one of the last four? Please try it and
[say how it went](https://github.com/Dicion/base-power-dashboard/issues).
[More about chargers](docs/CHARGERS.md), including ones that cannot be added.

## Moving or sharing it

Everything lives in this folder. To move it, stop it, copy the folder, and start it in
the new place. It does not matter if that runs a different system.

To give it to someone, share the git repository, or copy the folder **without
`config/` and `data/`**. Those two hold your login and your history.

## More

- [Installing](docs/INSTALL.md): Windows, Linux, Mac, NAS
- [Updating](docs/UPDATING.md): getting a new version, on each kind of device
- [What is new](CHANGELOG.md) in each version
- [Configuration](docs/CONFIGURATION.md): settings, car charger, IFTTT, login, logo
- [Car chargers](docs/CHARGERS.md): which work, and adding another
- [Proxmox](docs/PROXMOX.md): running it full time in a VM
- [Wall tablet](docs/TABLET.md): kiosk setup, Samsung settings, mounting
- [Operations](docs/OPERATIONS.md): backup, when something is wrong
- [Architecture](docs/ARCHITECTURE.md): how it works, what is stored
- [Base API](docs/BASE-API.md): what the cloud service returns, and its quirks
- [Security](docs/SECURITY.md)
- [Ideas](docs/ROADMAP.md)

To change the code, start with [AGENTS.md](AGENTS.md): how to test it, what must
stay true, and known issues. It needs Python 3.11 or newer.
