# Base Power Dashboard

A local web dashboard for a [Base Power](https://www.basepowercompany.com/) home
battery. It runs in one small container, keeps its own history, and works on a
wall tablet, a phone or a desktop. Home Assistant is not needed. If you have an
[OpenEVSE](https://www.openevse.com/) car charger it can show the car's share too.

Unofficial, and not affiliated with Base Power. It reads the same cloud service
the Base phone app uses, which is undocumented and could change.

## Start

You need Docker and nothing else.

```bash
./scripts/setup.sh    # creates config/config.toml
./scripts/login.sh    # emails you a code, then saves your login
./scripts/start.sh    # builds and runs it, prints the address
```

Skip `login.sh` to look around with demo data first. Stop with
`./scripts/stop.sh`. Run `./scripts/start.sh` again after changing the config or
updating the code.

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
| System | Is the data fresh, what hardware is there, light or dark |

Landscape screens from 900 by 520 up never scroll. Below about 750 high, the bottom
of a side panel can be cut off, so use full screen on a tablet. Phones and portrait
tablets scroll normally.

## Moving or sharing it

Everything lives in this folder. To move it, stop it, copy the folder, and run
`./scripts/start.sh` in the new place.

To give it to someone, share the git repository, or copy the folder **without
`config/` and `data/`**. Those two hold your login and your history.

## More

- [Configuration](docs/CONFIGURATION.md): settings, login, logo
- [Proxmox](docs/PROXMOX.md): running it full time in a VM
- [Wall tablet](docs/TABLET.md): kiosk setup, Samsung settings, mounting
- [Operations](docs/OPERATIONS.md): backup, updates, when something is wrong
- [Architecture](docs/ARCHITECTURE.md): how it works, what is stored
- [Base API](docs/BASE-API.md): what the cloud service returns, and its quirks
- [Security](docs/SECURITY.md)
- [Ideas](docs/ROADMAP.md)

To change the code, start with [AGENTS.md](AGENTS.md): how to test it, what must
stay true, and known issues. It needs Python 3.11 or newer.
