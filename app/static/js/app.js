import * as pages from "./pages.js";
import { signin, skipped } from "./signin.js";
import { ago, fill, h, icon, setZone, span, when } from "./ui.js";

const SECTIONS = {
  overview: "Overview", power: "Power", battery: "Battery", grid: "Grid",
  energy: "Energy", ev: "EV", events: "Events", reports: "Reports", system: "System",
};
const REFRESH = 20000;
const $ = (id) => document.getElementById(id);

let page, current, summary, failed = false, skew = 0;

// Tells the server apart one open page from another. New each time, and means nothing.
const viewer = Math.random().toString(36).slice(2);

const get = async (path) => {
  const response = await fetch(`/api/${path}`, { headers: { "X-Viewer": viewer }, signal: AbortSignal.timeout?.(10000) });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
};

// -- appearance ---------------------------------------------------------------

const dark = matchMedia("(prefers-color-scheme: dark)");
const theme = {
  get: () => localStorage.getItem("theme") || summary?.site.theme || "auto",
  set(value) { localStorage.setItem("theme", value); theme.apply(); },
  apply() {
    const want = theme.get();
    document.documentElement.dataset.theme = want === "auto" ? (dark.matches ? "dark" : "light") : want;
  },
};
dark.addEventListener("change", theme.apply);
theme.apply();

// In slow mode this device does not count as someone watching, so the server keeps
// to the background rate. A cookie, so the server sees it. Its name is long because
// everything served from one address shares its cookies, whatever the port.
const slow = {
  get: () => /(^|; )base_power_slow_mode=1/.test(document.cookie),
  async set(on) { slow.write(on); await refresh(); },
  write(on) { document.cookie = `base_power_slow_mode=${on ? 1 : 0}; Max-Age=${on ? 34560000 : 0}; Path=/; SameSite=Lax`; },
};
// Browsers forget a cookie after 400 days, so start the count again each time.
if (slow.get()) slow.write(true);

// -- navigation ---------------------------------------------------------------

const brand = h("a.brand", { href: "#overview", "aria-label": "Base Power, overview" });
const logo = h("img", { alt: "Base Power", src: "/brand/logo.svg" });
logo.addEventListener("error", () => logo.replaceWith(h("span", null, "Base")));
brand.append(logo);
// On every page, so that a screenshot of any of them shows the version.
const version = h("div.version");
function rail() {
  const shown = Object.entries(SECTIONS).filter(([key]) => key !== "ev" || summary?.ev);
  if ($("rail").children.length === shown.length + 2) return;
  fill($("rail"), brand, version, shown.map(([key, label]) => h("a", { href: `#${key}`, "data-key": key }, icon(key), label)));
  mark();
}
const mark = () => document.querySelectorAll("#rail a[data-key]").forEach((a) => {
  if (a.dataset.key === current) a.setAttribute("aria-current", "page");
  else a.removeAttribute("aria-current");
});

function route() {
  const [key, ...args] = location.hash.slice(1).split("/");
  const known = key === "signin" ? summary?.sign_in : SECTIONS[key] && (key !== "ev" || summary?.ev);
  const name = known ? key : "overview";
  current = name;
  document.body.classList.toggle("signing-in", name === "signin");
  mark();
  $("controls").replaceChildren();
  const quiet = (promise) => promise?.catch?.(() => { failed = true; status(); });
  page = (name === "signin" ? signin : pages[name])({
    controls: $("controls"), theme, slow,
    get summary() { return summary; },
    async post(path, body) {
      const response = await fetch(`/api/${path}`, {
        method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json", "X-Dashboard": "1" },
      });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "That was not accepted");
      await refresh();
      return answer;
    },
    // A page that is no longer showing must not hear about a late answer.
    get: (path) => { const mine = name; return get(path).then((d) => (mine === current ? d : new Promise(() => {}))); },
  }, ...args);
  page.quiet = quiet;
  $("view").replaceChildren(page.el);
  if (summary) page.update?.(summary);
  heading();
  scrollTo(0, 0);
}

// -- the sentence at the top --------------------------------------------------

// Old enough to worry about: well past when the next reading was due.
const stale = (d) => Math.max(600, 2 * d.polling.rate);

function sentence(d) {
  const live = d.live;
  if (!live) return [d.health.sources.live.error || "Waiting for the first reading from Base", false];
  if (d.now - live.ts > stale(d)) return [`No new reading for ${span(d.now - live.ts)}. This is the last known state.`, true];
  const left = span(live.backup_h * 3600);
  const car = d.ev?.charging;
  if (car && live.state === "offGridOutage") return [`The grid is down and the car is charging from the battery. About ${left} left at this rate.`, true];
  if (d.ev?.paused_for_battery && live.state === "offGridOutage") return [`The grid is down and the car is paused. The battery has about ${left} left at this rate.`, true];
  switch (live.state) {
    case "onGrid":
      if (live.battery_kw >= 0.1) return ["The grid is up and the battery is supporting it", false];
      if (live.battery_kw <= -0.1) return ["The grid is up and the battery is charging", false];
      if (car) return [`The grid is up, the battery is ${live.soc >= 97 ? "full" : "ready"} and the car is charging`, false];
      return [live.soc >= 97 ? "The grid is up and the battery is full" : "The grid is up and the battery is ready", false];
    case "offGridOutage": return [`The grid is down. The battery has about ${left} left at this rate.`, true];
    case "offGridNoHomePower": return ["The grid is down and the battery is not powering the house", true];
    case "offGridOvercurrent":
    case "offGridOvercurrentStandby": return ["The battery is overloaded. Turn something large off.", true];
    case "telemetryUnavailable": return ["The battery is not reporting. It will still back up the house.", false];
    default: return ["Base sent a battery state this dashboard does not know", false];
  }
}

function heading() {
  const title = $("title");
  if (current === "overview" && summary) {
    const [text, alert] = sentence(summary);
    title.textContent = text;
    title.className = alert ? "alert" : "";
  } else {
    title.textContent = SECTIONS[current] || "Sign in";
    title.className = "";
  }
  document.title = summary ? `${SECTIONS[current] || "Sign in"} · ${summary.site.name}` : "Base Power";
  const off = summary?.live?.state.startsWith("offGrid");
  document.querySelector('#rail a[data-key="grid"]')?.classList.toggle("has-alert", Boolean(off));
}

function status() {
  const now = Date.now() / 1000 + skew;
  $("clock").textContent = when(now, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  version.textContent = summary ? `v${summary.health.version}` : "";
  $("rate").textContent = summary ? `Polling Rate: ${summary.polling.rate}s` : "";
  $("rate").dataset.version = version.textContent;
  const el = $("fresh");
  if (summary?.site.public && !failed) {
    if (!el.querySelector("a")) fill(el, "Public demo. ", h("a.link", { href: "https://github.com/Dicion/base-power-dashboard", target: "_blank" }, "Get it on GitHub"));
    el.className = "";
    return;
  }
  if (summary?.sign_in && !failed) {
    const ended = summary.sign_in === "ended";
    if (el.dataset.offer !== summary.sign_in) fill(el, ended ? "Your Base sign-in has ended. " : "Demo data. ", h("a.link", { href: "#signin" }, ended ? "Sign in again" : "Sign in"));
    el.dataset.offer = summary.sign_in;
    el.className = ended ? "bad" : "";
    return;
  }
  delete el.dataset.offer;
  const error = summary?.health.sources.live.error;
  const age = summary?.live ? now - summary.live.ts : null;
  el.className = failed || error || (age !== null && age > stale(summary)) ? "bad" : "";
  el.textContent = failed ? "Lost contact with the dashboard server"
    : error || (age === null ? "Starting up" : `Updated ${ago(age)}`);
}

async function refresh() {
  try {
    summary = await get("summary");
    skew = summary.now - Date.now() / 1000;
    failed = false;
    setZone(summary.site.timezone);
    theme.apply();
    rail();
    page.update?.(summary);
    heading();
  } catch {
    failed = true;
  }
  status();
  catchUp();
}

// Opening the page makes the server ask Base right away. Look again once it has.
let caughtUp = 0;
function catchUp() {
  const { live, now, polling, health } = summary || {};
  if (failed || !live || health.sources.live.error || now - live.ts < polling.rate * 1.1 || Date.now() - caughtUp < 15000) return;
  caughtUp = Date.now();
  setTimeout(refresh, 3000);
}

// A wall tablet left on a detail page drifts back to the overview.
let touched = Date.now();
for (const type of ["pointerdown", "pointermove", "keydown"]) addEventListener(type, () => { touched = Date.now(); }, { passive: true });

addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => !document.hidden && refresh());

page = {};
await refresh();
rail();
if (summary?.sign_in === "first" && !skipped()) history.replaceState(null, "", "#signin");
route();
setInterval(status, 1000);
let beat = 0;
setInterval(async () => {
  // With the screen off nobody is watching, so do not say so.
  if (!document.hidden) await refresh();
  beat += 1;
  if (!document.hidden && beat % 3 === 0) page.quiet?.(page.refresh?.());
  const idle = summary?.site.idle_return;
  if (idle && current !== "overview" && current !== "signin" && Date.now() - touched > idle * 1000) location.hash = "overview";
}, REFRESH);
