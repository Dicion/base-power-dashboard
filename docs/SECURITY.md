# Security

- **There is no login on the dashboard.** Anyone on your network who can reach
  the port can see your energy use, bill and Wi-Fi name. Do not forward the port
  to the internet. For remote access use a VPN such as WireGuard or Tailscale.
- **`config/config.toml` is your Base login.** Anyone holding it can act as you
  with Base. The scripts keep it readable only by you, and git ignores
  everything in `config/` except the template.
- **It cannot control the battery.** `providers/base.py` refuses any call that is
  not on its read-only list, and a test checks that.
- **It can control a car charger, if you allow it.** With `allow_control = true`
  anyone on your network can press the buttons, as they already can on the
  charger's own page unless you set a password there. It is off by default.
  - The current can only be lowered. An OpenEVSE override can go past the
    charger's own limit, which protects the wiring, so the server reads that limit
    before every change and refuses anything above it.
  - Every change ends when the car is unplugged.
  - Other websites cannot press the buttons through your browser.
- Anyone on your network can change the polling rate on the System page, between 30 and
  600 seconds.
- Errors shown on the page never include addresses or tokens.
- When asking for help, share `/api/health` and the log, not `config/` or `data/`.
