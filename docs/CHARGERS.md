# Car chargers

Set one up on the dashboard under **System**, then **Settings**. The settings themselves are
explained in [CONFIGURATION.md](CONFIGURATION.md#car-charger).

## Models

| Model | Tested | How it is read | What you need | Controls |
|---|---|---|---|---|
| OpenEVSE | Yes | On your network | Its address | Pause, current, energy limit |
| Tesla Wall Connector, Gen 3 | No | On your network | Its address | No, Tesla offers no way |
| Grizzl-E Connect and Ultimate | No | On your network | Its address, and the user name and password under Page Access on its own page | Pause, untested |
| Emporia | No | Through your Emporia account | Email and password | Pause, untested |
| Wallbox, such as the Pulsar Plus and Pulsar Pro | Partly | Through your Wallbox account | Email and password | Pause, untested |

**Untested** means it was written from what others have published, and tried only against
sample answers, never a real charger. Expect that something may be wrong or missing. Until you
turn on **Control buttons**, an untested charger is only read, never told to do anything.

**Partly**, for Wallbox: it signs in to a real account and reads two real Pulsar Pros, but no car was
charging at the time. So plugging in, power and energy during a charge are still to be checked.

**[Please report how it goes](https://github.com/Dicion/base-power-dashboard/issues)**, also if
it simply works, so the label can go. Say which model and firmware you have, and compare these
with the charger's own app:

- Does it notice plugging in, charging, and unplugging?
- Are the power, and the energy of a whole charge, about right?
- Does anything show an error under System? Copy its exact words.

**If you turn on Control buttons**, please try this with your own car, and report each step:

1. While it charges, press **Pause charging** on the EV page. Does charging really stop, by the
   car or the charger's own app? How long until the page says so?
2. Press **Resume charging**. Does it start again?
3. Pause again, unplug, wait two minutes, and plug in. Does it charge? Does the charger's own
   app still say paused or off?
4. Pause again, stop the dashboard, unplug and plug in. Does it charge? This tells us whether
   the charger ends a pause by itself.

If a charger is stuck on paused or off, turn it on again in its own app.

Never post `config.toml`, or a password.

### Good to know

- **On your network** is better than through an account. It is quicker, keeps your account
  password out of the config file, and works when the company's service does not.
- Accounts that sign in with Google or Apple have no password of their own, so they do not work.
- Emporia and Wallbox do not give a lifetime total here, so "All time" is not shown. Energy
  used while the dashboard is off may be missed if the car was unplugged and plugged in again.
- **A pause on Grizzl-E, Emporia and Wallbox may outlast the car.** So when a car paused from here
  is unplugged, the dashboard ends the pause itself: at once on Grizzl-E and Emporia, and when
  the next car is plugged in on Wallbox. If the dashboard is off at that time, it does so once it
  is back. A pause made in the charger's own app is left alone.
- On Grizzl-E and Emporia, pausing means turning the charger off, as they have no other pause.
- Only pausing is there for these three. Their current is a lasting setting that protects the
  wiring, so it is left to their own apps.
- Changing the model clears the address, password and serial number of the last one. History is kept.
- On a Grizzl-E Duo, only the first cable is read.
- Set a password under Page Access on a Grizzl-E. Until you do, anyone on your network can
  change its settings from its own page.

## Looked at, and not added

Checked in December 2026.

| Charger | Why not |
|---|---|
| ChargePoint Home Flex | Only through ChargePoint's service, which blocks sign-ins by programs. The way around it is copying a cookie out of a browser again and again |
| Ford Charge Station Pro | Can be read on the network, but only a few people have worked on it, and it becomes unreliable when asked often |
| JuiceBox | Its maker closed its US business in 2024 |
| Autel, and many others | Mostly read through OCPP, below |

**OCPP** is an open standard that many chargers speak, among them Autel, some Wallbox and some
Grizzl-E models. It works the other way around: the charger connects to the dashboard, which
then takes the place of the maker's own service. That would cover many brands at once, but it is
a much larger piece of work, and people would have to change settings in the charger.

## Adding a model

A model is one file in `app/chargers/` and one line in `MODELS` in `app/chargers/__init__.py`.
The dropdown, the boxes under it, the saved settings and the checks all follow from that.

1. Copy the closest file. `tesla.py` is the shortest, `grizzl_e.py` has a password, and
   `wallbox.py` signs in to a service.
2. Fill in the facts at the top. `base.py` explains each one:

   | Fact | |
   |---|---|
   | `id` | Saved in people's config files. Never change it afterwards |
   | `name`, `note` | What the Settings page shows |
   | `tested` | Leave it `False` until someone has used it with a real charger |
   | `controls` | What it can be told: `"pause"`, `"current"`, `"limit"`. See below |
   | `pause_ends_on_unplug` | `True` only once seen on a real one. Otherwise the dashboard ends the pause |
   | `resume_needs_car` | `True` if resuming does nothing until a car is plugged in |
   | `settles` | Seconds before a reading shows what it was just told |
   | `every` | Seconds between readings, at most 100 |
   | `cloud` | The company's name, if it is read over the internet |
   | `boxes` | What to ask for: `address`, `username`, `password`, `serial` |

3. Write `fetch`. It returns a `ChargerReading`, in kW, kWh, amps, volts and Celsius. Turn the
   charger's own states into the ones in `base.py`. Set `device` to something only this charger
   has, with the model in front, so another charger's counter is not taken for energy.
4. If there is a lifetime counter, fill in `total_kwh`: then nothing is lost while the dashboard is
   off. If not, leave it `None`, and energy is counted from `session_kwh`.
5. For trouble, raise `NotACharger`, `LoginRefused` or `ChargerError`, in words fit for a wall.
   Let `httpx` errors through. Never put a password, token or address in a message.
6. Add it to `tests/test_chargers.py`, with a real answer from the charger if you can get one.
7. Add it to the table above.

**Pausing** is one more function, `pause(on)`, and `paused` in the reading. It may be added
untested, as controls are off until someone turns them on, and the page says it was not tried.

**Current and limits** are not to be added untested. The current must never go above the charger's
own limit, which protects the wiring: read that limit just before each change. And it should end
when the car is unplugged, as it does on OpenEVSE.

### Where the facts came from

| Model | Source |
|---|---|
| OpenEVSE | Its firmware's source, and a real one |
| Tesla | [tesla-wall-connector](https://github.com/einarhauks/tesla-wall-connector) and Home Assistant |
| Grizzl-E | [grizzl_e-for-HA](https://github.com/mclare/grizzl_e-for-HA), [Grizzl-E_REST](https://github.com/snarfattack/Grizzl-E_REST) and [eveus](https://github.com/ABovsh/eveus) |
| Emporia | [PyEmVue](https://github.com/magico13/PyEmVue/blob/master/api_docs.md) |
| Wallbox | [wallbox](https://github.com/cliviu74/wallbox) and Home Assistant |

Things that are guesses, to check first when someone has one:

- **Tesla:** power is the grid voltage times the car's current, which is right for a North American
  home. It is not known how often the lifetime counter moves during a charge.
- **Grizzl-E:** state 6 is called "disabled" by one source and "paused" by another.
- **Wallbox:** states 161 and 162, "Ready", are taken to mean that no car is plugged in. So are 0 and
  163, "Disconnected", which may instead mean that the charger itself is offline.
- **All three pauses:** whether they end on unplugging, and on Wallbox, whether resuming works with no car.
- **Emporia:** the sign-in was written for this dashboard. It gives the same answers as a widely used
  library, but has never signed in to a real account.
