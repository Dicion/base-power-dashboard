# Security

- **There is no login on the dashboard.** Anyone on your network who can reach
  the port can see your energy use, bill and Wi-Fi name. Do not forward the port
  to the internet. For remote access use a VPN such as WireGuard or Tailscale.
- **`config/config.toml` is your Base login.** Anyone holding it can act as you
  with Base. It also holds your IFTTT key and charger password, if you use those. The scripts keep it readable only by you, and git ignores
  everything in `config/` except the template.
- **It cannot control the battery.** `providers/base.py` refuses any call that is
  not on its read-only list, and a test checks that.
- **It can control a car charger, if you allow it.** With control buttons on
  anyone on your network can press the buttons, as they already can on the
  charger's own page unless you set a password there. It is off by default.
  - The current can only be lowered. An OpenEVSE override can go past the
    charger's own limit, which protects the wiring, so the server reads that limit
    before every change and refuses anything above it.
  - Every change ends when the car is unplugged.
  - Other websites cannot press the buttons through your browser.
- **Anyone on your network can change what is on the Settings page**: the polling rate, the
  car charger and whether it can be controlled, and the IFTTT key. To prevent that for a
  setting, set it in the compose file, which locks it.
  - A saved password or key is never sent back to the page. It can only be replaced or
    removed.
  - Changing the charger's address removes its saved password, so it cannot be sent to
    another device.
- **IFTTT** is the only place anything is sent to, other than Base, its sign-in service
  and your charger, and only if you turn it on. It gets the event name, the charge and the backup time. Anyone with
  your Webhooks key can set off your Applets, and so can anyone on your network with the
  test buttons. Think of that before an Applet unlocks or opens anything.
- Errors shown on the page never include addresses or tokens.
- When asking for help, share `/api/health` and the log, not `config/` or `data/`.
