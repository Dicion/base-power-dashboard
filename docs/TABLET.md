# Wall tablet

Any tablet with a current browser works. Use it in landscape and full screen: the
layout never scrolls in landscape, and on a short screen the browser's own bars can
make the side panels on the EV and System pages scroll.

Left alone on another page, the dashboard returns to the overview after three
minutes. `idle_return_seconds` in the config changes that.

**Turn on slow mode** on the tablet: System, then Settings, under Polling rate. A screen that is
always on otherwise looks like someone is always watching, and the dashboard asks Base
for news four times as often, day and night. The numbers are then up to 4 minutes old
instead of 1, and [automations](CONFIGURATION.md#polling-rate) can start that much later.
If the tablet turns its screen off until someone walks up, you may not need
it: check that the rate at the top right of another device in slow mode drops to 240s.

## Android

1. Install **Fully Kiosk Browser** and set its start address to the dashboard.
2. In its settings turn on full screen, keep screen on, and launch on boot. It can
   also dim the screen and wake it when someone walks up.
3. Set the tablet's lock screen to None.

On a Samsung tablet, also (names vary a little between versions):

- **Battery protection:** choose Maximum 80%. A tablet held at 100% for months wears
  its battery and can make it swell. If the screen or back bulges, stop using it.
- **Never sleeping apps:** add Fully Kiosk, or Samsung may close it.
- Turn off auto restart and automatic system updates, so it is not left at a lock
  screen.

## iPad

Open the dashboard in Safari, choose Share, then Add to Home Screen. Set Auto-Lock to
Never, and use Guided Access to keep it on that page.

## Before mounting it

- Read it from where you will stand. The large numbers carry across a room; the small
  labels are for up close.
- Its Wi-Fi access point needs backed-up power to keep working in an outage.
- The dashboard has no login. If control buttons are on, anyone at the tablet can
  operate the car charger. They can also change the settings and press the IFTTT test
  buttons, which run your Applets for real.
- An OLED screen can keep a faint image of a picture shown for months. Dim it at night,
  or choose an LCD tablet.
