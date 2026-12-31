# Notes for whoever works on this next

For AI assistants and people changing the code. Users should start at
[README.md](README.md).

**Look for `site-notes.md` too**, in `config/` or in `../base-power-dashboard-private/`.
If it exists it is private and says where this install runs, what is attached to it
and what is still to do. Put anything about one particular home there, never in this
file or in `docs/`.

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) before changing how data is read
or stored, and [docs/BASE-API.md](docs/BASE-API.md) before touching
`app/providers/base.py`.

## What the owner asked for

- Runs on any Docker, anywhere, not just Linux with shell scripts.
- Self-contained in one folder, easy to move and to give away. Every per-install
  setting and the login live in `config/config.toml`. No Home Assistant.
- Local network only. The pages load nothing from the internet.
- No scrolling at 1920x1080. Summary first, tap a tile for its page.
- Base's colors, with the logo supplied privately because it is their trademark.
- Every switch to battery and every return to grid is its own line in the log.
- The car always has its own color and cost, apart from the house. It shows on the
  overview only while plugged in.
- Never name a car make or model, and use a generic car icon. Naming a charger's maker is fine.
- Car charger support is one switch and a dropdown of models. Another model is another
  entry, not other changes: see [docs/CHARGERS.md](docs/CHARGERS.md#adding-a-model).
- With the charger turned off, nothing about a car appears anywhere except its own settings.
- Common settings are on the page, in a Settings tab next to Status, and need no restart.
- The page says plainly that automations wait for the polling rate.

## Things that must stay true

- Go easy on Base. Thousands of homes may run this. The rates and the waiting after a
  failure are in `app/pace.py`, and the reasons in `docs/ARCHITECTURE.md`.
- Base is read-only. Do not add calls to the allowlist that change anything.
- The dashboard must never raise the car's current above the charger's own limit. An
  OpenEVSE override can, so the limit is read fresh before every change.
- Untested charger models may have a pause, as the owner wants people to be able to try it. The
  page must say it was not tried. Changing the current needs a real charger to test on first.
- A pause made from here must not outlast the car. Unless a charger is known to end it on
  unplugging, `ev_guard.py` does, for pauses by a person too.
- The old `[openevse]` part of the config and the `OPENEVSE_` names keep working.
- Controls need `allow_control = true` and the header `X-Dashboard: 1`. The header
  is what stops other websites from pressing the buttons.
- `ev_guard.py` ends only pauses made from here, and does nothing while the grid state is
  unknown.
- Only one copy may run with real data. Two would both renew the same login and
  both control the charger. Use `provider = "mock"` for development.
- Every platform keeps working: when a script or `compose.yaml` changes, change the
  others to match (`.sh`, `.cmd`, `compose.nas.yaml`, `docs/INSTALL.md`,
  `docs/UPDATING.md`).
- TrueNAS's catalog has its own setup for the image and takes new versions without asking. So these
  must keep working: `python -m app --config /app/config/config.toml --port N`, `/app/config` and
  `/app/data`, `/api/health`, any user ID, and `bash` and `grep` in the image for its health check.
  To change one, change `ix-dev/community/base-power-dashboard` in `truenas/apps` along with it.
- The dashboard has no login or PIN. That is the owner's choice: it is for a home network.
- In a public demo (`PUBLIC_DEMO`) strangers share one copy. Only `/api/ev/control` may change
  anything, and nothing may contact another service. `render.yaml` runs one on Render,
  at https://base-power-dashboard-demo.onrender.com.
- The page may sign in to Base only when there is no login or it has ended, and never to another home
  than the one recorded. In `config.toml` nobody but the running copy may write the login, so the old
  copy stops saving its own once someone has signed in anew.
- Never send a saved password or key to the page, or let one into a log or an error. The
  IFTTT key is part of its web address, so the text of an `httpx` error can contain it.
- Any new setting needs a default, so an older `config.toml` keeps working, a name in
  `ENVIRONMENT` in `app/config.py` so a NAS can set it without the file, plus an
  explanation in `config/config.example.toml` and `docs/CONFIGURATION.md`.

## Working on it

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q
./scripts/start.sh                 # local copy; keep provider = "mock"
./scripts/deploy.sh USER@HOST      # send to the machine that runs it
```

A test must not depend on how fast the computer is: GitHub's is sometimes slow, and a failed test
there stops the release. Wait for the thing to happen, with a generous limit.

After a deploy, check `/api/health`: every source should have `"error": null`.
Browsers left open may need a reload to pick up new pages.

After a layout change, look at every page (`#overview`, `#power`, `#battery`,
`#grid`, `#energy`, `#ev`, `#events`, `#reports`, `#system`, `#system/settings`, `#signin`) at 1920x1080,
1280x800, 1024x768 and a phone size. Above 900x520 in landscape the page cannot
scroll. Side panels then scroll on their own, but anything else that does not fit is
**silently cut off**. Compare `scrollHeight`
with `clientHeight` on the panels; a glance at the screen is not enough.

The pictures in `images/` are of the demo, taken with headless Chrome at 1920x1080 and
double resolution, the tablet at 1280x800 and the phone at 412x892 and three times. Only ever
use demo data for them. Turn the charger on in the config **before the first start**: the made-up
day is only written once, and otherwise the car is missing from the house's total. A new browser gets
the sign-in page first: press the demo button, or set `base-power-demo` in its `localStorage`.

The version is in `pyproject.toml` and `app/`; search for the old number. Say what changed, in words
for users, at the top of `CHANGELOG.md`. TrueNAS's app store links to it.

Every push to `main` on GitHub runs the tests. **A push with a new version is a release:** it publishes
the image for Intel/AMD, ARM64 and ARMv7 to `ghcr.io/dicion/base-power-dashboard`, which NAS users and
app stores pull, and updates the public demo if the secret `RENDER_DEPLOY_HOOK` is set. A push without one
publishes nothing, as replacing an image looks like an update to TrueNAS. See `.github/workflows/image.yml`.

It is in Unraid's and TrueNAS's app stores. Neither needs anything from us for a new version. Unraid's
template is the repository `Dicion/unraid-templates`.

**Raise the version once per push that changes the code**, from the number on GitHub, not from
the last commit here: `git show origin/main:pyproject.toml`. Several commits waiting to be pushed
share one number. The image is also published under it, and people on a NAS update by typing it
in, so a number that was pushed is never used again. Changes to the docs alone do not need one.

The `.cmd` files were tested in Wine with a stand-in for Docker, not on real Windows.

Before a commit, check that no token, email, street address or private IP is staged.

## Known issues

- Text is at its 12px minimum at 1280x800. A larger-text option has been offered but
  not asked for.

## IFTTT facts that are easy to get wrong

- Newer keys have a dot in them: `v2.` and then the rest. 0.7.0 refused those.
- IFTTT shows the key at the end of an address, so people paste the whole thing.
  `clean_key` takes the key out of it. Only the page does this, not the file or `IFTTT_KEY`.
- "Receive a web request" uses `/with/key/`. The JSON trigger uses `/json/with/key/`, and
  neither sets off the other.
- A wrong event name is still answered with success. A wrong key gets 401.
- The tests use a stand-in. With a real key, both test buttons ran real Applets on
  30 December 2026. Never put a real key in a test, a picture or the docs.
- Event names are in people's Applets. Changing one breaks them without a word.

## OpenEVSE facts that are easy to get wrong

- `amp` is in milliamps, `power` in watts, temperatures in tenths of a degree C,
  `session_energy` in Wh, but `total_energy` in kWh.
- States: 0 starting up, 1 no car, 2 connected, 3 charging, 254 sleeping, 255
  disabled, 4 to 17 faults.
- **State 0 says "no car" without having looked**, for about 10 seconds after
  power-up. Such readings are ignored. Trusting them once turned one charge into five.
- `/config` is also wrong at that moment: `firmware` is blank and the current limit is
  missing. Such an answer is never kept.
- `session_energy` runs until the car is unplugged, not until charging stops.
- Counters are saved to flash every 5 minutes while charging and reloaded on power-up.
  So after a power cut both the session and the lifetime count can go **down** a
  little. That is the same charge, not a new one.
- A car unplugged while the charger has no power leaves the old session total behind,
  and the next charge continues from it. That is why `ev.py` adds up energy itself.
- An override, including a pause, may not survive a power cut. The guard checks again
  at every reading, so an outage pause is put back.
- In state 255 the firmware always reports "no car". Pausing gave 254 on the charger
  tested. If a charger gives 255, the dashboard would log an unplug.
- `POST /override` replaces every property, so send all of them each time.
  `auto_release` ends the override when the car is unplugged.
- Written against WiFi firmware 6.0.0 and controller 8.2.2.
