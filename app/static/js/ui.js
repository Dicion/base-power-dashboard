// Small helpers shared by every page: elements, formats, words, tables.

export function h(spec, props, ...children) {
  const [tag, ...classes] = spec.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "style") el.style.cssText = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  return fill(el, ...children);
}

// Replace what is inside an element. Skips null and false, which the DOM's own
// replaceChildren would print as words.
export function fill(el, ...children) {
  el.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

const NS = "http://www.w3.org/2000/svg";
export function s(tag, props, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value !== undefined && value !== null) el.setAttribute(key, value);
  }
  el.append(...children.flat());
  return el;
}

const ICONS = {
  overview: "M3 11.5 12 4l9 7.5M5.5 10v10h13V10M10 20v-5.5h4V20",
  power: "M13 2.5 5 13.5h6l-1 8 8-11h-6z",
  battery: "M3 8h15v9H3zM21 11v3M6.5 11v3M10 11v3",
  grid: "M12 2v20M8 22l4-14 4 14M4.5 6h15M6.500 10.500h11M4.500 6v2.500M19.500 6v2.500M9 18h6",
  energy: "M4 20V11M9.300 20V5M14.700 20v-7M20 20V8",
  events: "M12 3.500 2.500 20h19zM12 10v4.500M12 17.300v.2",
  reports: "M6 2.500h8.500L19 7v14.500H6zM14 2.500V7.500h5M9 12h7M9 16h7",
  system: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.700v4.600M9 14.700v4.600",
  ev: "M3 16v-3.500l2.300-1L8 7h7.200l3.600 4.500 2.200 1V16h-2.300M8.600 16h6.100M3 16h1.300M6.500 14a2 2 0 1 0 0 4 2 2 0 0 0 0-4M16.700 14a2 2 0 1 0 0 4 2 2 0 0 0 0-4M12.300 8.600l-1.400 2.200h2l-1.400 2.200",
  solar: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M5.300 18.700l1.400-1.400M17.300 6.700l1.400-1.400",
};
export const iconPath = (name) => ICONS[name];
export const icon = (name) =>
  s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", fill: "none", stroke: "currentColor",
    "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" },
  s("path", { d: ICONS[name] }));

// -- numbers and times ------------------------------------------------------

let zone;
const cache = new Map();
export const siteZone = () => zone;
export const setZone = (tz) => { zone = tz || undefined; cache.clear(); };
export function when(ts, options) {
  const key = JSON.stringify(options);
  if (!cache.has(key)) cache.set(key, new Intl.DateTimeFormat([], { ...options, timeZone: zone }));
  return cache.get(key).format(new Date(ts * 1000));
}
export const clock = (ts) => when(ts, { hour: "numeric", minute: "2-digit" });
export const dayTime = (ts) =>
  when(ts, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
export const shortDay = (ts) => when(ts, { month: "short", day: "numeric" });

export function dayName(ts) {
  const key = (t) => when(t, { year: "numeric", month: "numeric", day: "numeric" });
  const now = Date.now() / 1000;
  return key(ts) === key(now) ? "Today" : key(ts) === key(now - 86400) ? "Yesterday" : shortDay(ts);
}

// A plain calendar date like 2026-12-29, which must not shift with time zones.
export const dateOf = (iso, options = { month: "short", day: "numeric" }) =>
  new Intl.DateTimeFormat([], { ...options, timeZone: "UTC" }).format(new Date(`${iso}T12:00:00Z`));

const missing = (v) => v === null || v === undefined || Number.isNaN(v);
export const num = (v, digits = 1) =>
  missing(v) ? "–" : Number(v).toLocaleString([], { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const kw = (v) => (missing(v) ? "–" : `${num(Math.abs(v), Math.abs(v) < 10 ? 1 : 0)} kW`);
export const kwh = (v) => (missing(v) ? "–" : `${num(v, Math.abs(v) < 100 ? 1 : 0)} kWh`);
export const volts = (v) => (missing(v) ? "–" : `${num(v, 0)} V`);
export const money = (v) =>
  missing(v) ? "–" : Number(v).toLocaleString([], { style: "currency", currency: "USD" });

export function span(seconds) {
  if (missing(seconds)) return "–";
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "under a minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  const days = Math.floor(hours / 24);
  return days < 10 && hours % 24 ? `${days} days ${hours % 24} h` : `${days} days`;
}
export function ago(seconds) {
  if (seconds < 90) return "just now";
  return `${span(seconds)} ago`;
}

// -- words ------------------------------------------------------------------

export const INCIDENTS = {
  outage: ["Grid outage", "alert", "The grid went down and the battery took over."],
  overcurrent: ["Battery overloaded", "alert", "The house asked for more than the battery can give."],
  no_home_power: ["House without power", "alert", "Off grid and the battery was not feeding the house."],
  voltage_low: ["Low grid voltage", "warn", "Voltage dropped below the normal band."],
  voltage_high: ["High grid voltage", "warn", "Voltage rose above the normal band."],
  telemetry_lost: ["Battery not reporting", "warn", "Base had no data from the battery. Backup still works."],
  cloud_unreachable: ["Base unreachable", "warn", "This dashboard could not get data from Base."],
  grid_support: ["Grid support", "info", "Base used the battery to help the grid."],
  ev_fault: ["Charger fault", "alert", "The car charger stopped itself."],
  ev_offline: ["Charger not answering", "warn", "The car charger could not be reached."],
  monitor_gap: ["Dashboard was off", "info", "Nothing was recorded, so events may be missing."],
};
export const incidentName = (i) => (INCIDENTS[i.type] || [i.type])[0];
export const incidentTone = (i) => (INCIDENTS[i.type] || [, "info"])[1];
export const incidentLength = (i, now) =>
  i.ended_at ? span(i.ended_at - i.started_at) : `${span(now - i.started_at)} so far`;
export function incidentDetail(i) {
  const text = i.detail ? `${i.detail}.` : (INCIDENTS[i.type] || [])[2] || "";
  if (i.type === "voltage_low" && i.extreme !== null) return `Fell to ${num(i.extreme, 1)} V.`;
  if (i.type === "voltage_high" && i.extreme !== null) return `Reached ${num(i.extreme, 1)} V.`;
  return text;
}

// One chronological log. An outage is two entries, leaving the grid and coming
// back, because each is a moment someone will want to look up.
const EV_EVENTS = {
  plugged_in: ["Car plugged in"],
  charging: ["Charging started"],
  stopped: ["Charging stopped", (x) => x && `${x} kWh so far.`],
  unplugged: ["Car unplugged", (x) => x && `Took ${x} kWh.`],
  control_pause: ["Paused from here"],
  control_resume: ["Resumed from here"],
  control_current: ["Current changed from here", (x) => `Set to ${x} A.`],
  control_limit: ["Limit set from here", (x) => `Stop at ${x} kWh.`],
  control_clear_limit: ["Limit removed from here"],
  auto_pause: ["Paused: house on battery", () => "Saving the battery for the house."],
  auto_resume: ["Resumed: grid is back"],
  auto_release: ["Pause ended: car unplugged", () => "Ready for the next car."],
  auto_pause_failed: ["Could not pause the car", () => "Still trying."],
  auto_resume_failed: ["Could not resume the car", () => "Still trying."],
};
export const evEntries = (events) => events.map((e) => {
  const [name, detail] = EV_EVENTS[e.kind] || [e.kind];
  return { ts: e.ts, kind: "ev", tone: e.kind.endsWith("_failed") ? "alert" : "ev", name, lasted: "", detail: detail?.(e.detail) || "" };
});

export function logEntries(incidents, switches, now, ev = []) {
  const moves = switches.map((m) => m.to === "battery"
    ? { ts: m.ts, kind: "switch", tone: "alert", name: "Switched to battery",
      lasted: m.ongoing ? `${span(now - m.ts)} so far` : "",
      detail: `The grid went down.${missing(m.soc) ? "" : ` Battery at ${num(m.soc, 0)}%.`}` }
    : { ts: m.ts, kind: "switch", tone: "good", name: "Back on grid power",
      lasted: `${span(m.seconds)} on battery`,
      detail: `Used ${num(m.used_kwh, 1)} kWh.${missing(m.soc) ? "" : ` Battery at ${num(m.soc, 0)}%.`}` });
  const rest = incidents.filter((i) => i.type !== "outage").map((i) => ({
    ts: i.started_at, kind: incidentTone(i) === "info" ? "info" : "warn", type: i.type, tone: incidentTone(i),
    name: incidentName(i), lasted: incidentLength(i, now), detail: incidentDetail(i), open: !i.ended_at,
  }));
  return [...moves, ...rest, ...evEntries(ev)].sort((a, b) => b.ts - a.ts);
}

export function batteryDoing(live) {
  if (!live || missing(live.battery_kw)) return "No reading";
  // Base's state first: while shut down, the power reading alone looks like idling.
  if (live.state.startsWith("offGridOvercurrent")) return "Overloaded";
  if (live.state === "offGridNoHomePower") return "Not powering the house";
  if (live.battery_kw <= -0.1) return "Charging";
  if (live.state === "offGridOutage") return live.battery_kw >= 0.05 ? "Powering the house" : "Standing by";
  if (live.battery_kw >= 0.1) return live.state === "onGrid" ? "Supporting the grid" : "Supplying power";
  return live.soc >= 97 ? "Full and ready" : "Ready";
}

const GENERATIONS = { GEN1: "Original battery", GEN3: "Base Core" };
export function hardware(info) {
  const list = info?.batteries || [];
  if (!list.length) return "–";
  const { generation, variant } = list[0];
  const name = GENERATIONS[generation] || generation;
  return list.length > 1 || variant === "DUAL" ? `${name}, double` : name;
}

// -- the car ------------------------------------------------------------------

export function evDoing(ev) {
  if (!ev.fresh) return "Charger not answering";
  if (ev.fault) return ev.fault;
  if (!ev.connected) return "No car plugged in";
  if (ev.charging) return "Charging";
  if (ev.paused_for_battery) return "Paused to save the battery";
  if (ev.paused) return "Paused";
  if (ev.limit_kwh && ev.session?.kwh >= ev.limit_kwh) return "Stopped at the limit";
  return "Plugged in, not charging";
}
// One figure, or a range when cars with different appetites share the charger.
export function miles(kwhUsed, perKwh) {
  if (!perKwh?.length || missing(kwhUsed)) return null;
  const [low, high] = [perKwh[0], perKwh.at(-1)].map((m) => Math.round(kwhUsed * m));
  return low === high ? `${low} mi` : `${low}–${high} mi`;
}
// Split totals into what is stacked in a bar: house and car if there is a
// charger, else grid and solar if there are panels, else one plain bar.
export function parts(rows, site, hasCar, field = "home") {
  const car = field === "home" ? "ev" : "ev_cost";
  const less = (row, k) => (missing(row[field]) ? null : row[field] - (row[k] || 0));
  if (hasCar) {
    return [{ label: "House", color: "home", values: rows.map((r) => less(r, car)) },
      { label: "EV", color: "ev", values: rows.map((r) => r[car] || null) }];
  }
  if (site.has_solar && field === "home") {
    return [{ label: "Grid and battery", color: "grid", values: rows.map((r) => less(r, "solar")) },
      { label: "Solar", color: "solar", values: rows.map((r) => r.solar) }];
  }
  return [{ label: field === "home" ? "Used" : "Cost", color: "home", values: rows.map((r) => r[field]) }];
}
export const legendOf = (bars) => (bars.length < 2 ? [] : bars.map((b) => h("span", { style: `--c:var(--${b.color})` }, b.label)));

// The car's power sits on top of the house's, so the top edge is the total.
export function stackedPower(t, home, ev) {
  const on = ev.map((v) => v > 0.02);
  const near = (i) => on[i] || on[i - 1] || on[i + 1];
  const house = home.map((v, i) => (v === null ? null : v - (ev[i] || 0)));
  return [
    { label: "House", color: "home", area: true, values: house },
    { label: "EV", color: "ev", strict: true, base: house, shown: ev, values: home.map((v, i) => (near(i) ? v : null)) },
  ];
}

// -- widgets ----------------------------------------------------------------

export function facts(rows) {
  return h("dl.facts", null, rows.filter(Boolean).map(([label, value, options]) =>
    h("div", null,
      h("dt", null, options?.color && h("i", { style: `background:var(--${options.color})` }), label),
      h(options?.bad ? "dd.bad" : "dd", null, value))));
}

export function segments(options, current, pick, label) {
  const root = h("div.segments", { role: "group", "aria-label": label });
  const buttons = options.map(([value, text]) => {
    const button = h("button", { type: "button", "aria-pressed": String(value === current) }, text);
    button.addEventListener("click", () => {
      buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
      pick(value);
    });
    return button;
  });
  root.append(...buttons);
  return root;
}

// A table that pages by however many rows fit, so nothing ever scrolls.
export function pagedTable({ columns, compact, footer, empty, onRow }) {
  let rows = [], page = 0;
  const body = h("tbody");
  const foot = h("tfoot");
  const table = h(compact ? "table.compact" : "table", null,
    h("thead", null, h("tr", null, columns.map((c) => h(c.num ? "th.num" : "th", { scope: "col" }, c.label)))),
    body, foot);
  const area = h("div.rows", null, table);
  const where = h("span");
  const back = h("button.button", { type: "button", "aria-label": "Previous rows" }, "‹");
  const next = h("button.button", { type: "button", "aria-label": "Next rows" }, "›");
  const pager = h("div.pager", { hidden: true }, where, back, next);
  const root = h("div.table", null, area, pager);
  back.onclick = () => { page -= 1; draw(); };
  next.onclick = () => { page += 1; draw(); };

  function draw() {
    if (!rows.length) {
      body.replaceChildren(h("tr", null, h("td", { colspan: columns.length }, h("span.note", null, empty || "Nothing here yet."))));
      foot.replaceChildren();
      pager.hidden = true;
      return;
    }
    const scrolls = getComputedStyle(document.body).overflowY !== "hidden";
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const rowHeight = (compact ? 1.72 : 2.55) * rem;
    const fixed = rowHeight * (footer ? 2 : 1);
    const room = root.clientHeight;
    const all = Math.floor((room - fixed) / rowHeight);
    const fit = scrolls ? 15 : all >= rows.length ? all : Math.max(1, Math.floor((room - fixed - 3.4 * rem) / rowHeight));
    const pages = Math.ceil(rows.length / fit);
    page = Math.min(Math.max(0, page), pages - 1);
    body.replaceChildren(...rows.slice(page * fit, (page + 1) * fit).map((row) => {
      const tr = h("tr", onRow && { tabindex: 0 }, columns.map((c) => h(c.num ? "td.num" : c.wide ? "td.wide" : "td", null, c.cell(row))));
      if (onRow) {
        tr.addEventListener("click", () => onRow(row));
        tr.addEventListener("keydown", (e) => e.key === "Enter" && onRow(row));
      }
      return tr;
    }));
    foot.replaceChildren(...(footer ? [h("tr.total", null, footer.map((text, i) => h(columns[i].num ? "td.num" : "td", null, text)))] : []));
    pager.hidden = pages < 2;
    where.textContent = `${page + 1} of ${pages}`;
    back.disabled = page === 0;
    next.disabled = page >= pages - 1;
  }
  new ResizeObserver(() => draw()).observe(root);
  return {
    el: root,
    set(nextRows, nextFooter, reset) {
      rows = nextRows;
      if (nextFooter !== undefined) footer = nextFooter;
      if (reset) page = 0;
      draw();
    },
  };
}

// A value nudged with two buttons, sent once the tapping stops.
export function stepper(label, step) {
  let pending = null, timer;
  const value = h("strong", { "aria-live": "polite" });
  const less = h("button.button", { type: "button", "aria-label": `Lower ${label.toLowerCase()}` }, "−");
  const more = h("button.button", { type: "button", "aria-label": `Raise ${label.toLowerCase()}` }, "+");
  let now, low, high, text, commit, disabled;
  const paint = () => {
    const v = pending ?? now;
    value.textContent = text(v);
    value.classList.toggle("waiting", pending !== null);
    less.disabled = disabled || v <= low;
    more.disabled = disabled || v >= high;
  };
  const nudge = (by) => () => {
    pending = Math.min(high, Math.max(low, (pending ?? now) + by * step));
    paint();
    clearTimeout(timer);
    timer = setTimeout(async () => { const v = pending; await commit(v); pending = null; paint(); }, 1200);
  };
  less.onclick = nudge(-1);
  more.onclick = nudge(1);
  return {
    el: h("div.stepper", null, h("span", null, label), less, value, more),
    set(options) { ({ now, low, high, text, commit, disabled = false } = options); paint(); },
  };
}
