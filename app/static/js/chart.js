// Line and bar charts in plain SVG, drawn at true pixel size so text stays crisp.
import { clock, h, num, s, siteZone, when } from "./ui.js";

const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize);

function niceTicks(low, high, count) {
  const raw = (high - low || 1) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((v) => v >= raw);
  const ticks = [];
  for (let v = Math.floor(low / step) * step; v < high + step * 0.999; v += step) ticks.push(Number(v.toFixed(6)));
  return ticks;
}
const tickText = (v, ticks) => {
  const step = ticks[1] - ticks[0];
  return num(v, step % 1 === 0 ? 0 : step * 10 % 1 === 0 ? 1 : 2);
};

// Seconds the site's clock is ahead of UTC at a moment.
function offset(ts) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: siteZone(), hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" })
    .formatToParts(new Date(ts * 1000));
  const [year, month, day, hour, minute] = ["year", "month", "day", "hour", "minute"].map((type) => Number(parts.find((p) => p.type === type).value));
  return Date.UTC(year, month - 1, day, hour, minute) / 1000 - Math.floor(ts / 60) * 60;
}

function timeTicks(t0, t1, width) {
  const steps = [3600, 7200, 10800, 21600, 43200, 86400, 172800, 432000, 864000, 2592000, 5184000];
  const want = Math.max(2, Math.floor(width / (rem() * 6)));
  const step = steps.find((v) => (t1 - t0) / v <= want) || steps.at(-1);
  const shift = offset(t1);
  const ticks = [];
  for (let t = Math.ceil((t0 + shift) / step) * step - shift; t <= t1; t += step) ticks.push(t);
  const text = (t) => step < 86400
    ? when(t, { hour: "numeric" })
    : step < 2592000 ? when(t, { month: "short", day: "numeric" }) : when(t, { month: "short", year: "2-digit" });
  return ticks.map((t) => [t, text(t)]);
}

class Chart {
  constructor(label) {
    this.svg = s("svg", { role: "img", "aria-label": label });
    this.tip = h("div.tip", { hidden: true });
    this.el = h("div.chart", null, this.svg, this.tip);
    this.cursor = null;
    new ResizeObserver(() => this.data && this.redraw()).observe(this.el);
    const move = (event) => {
      const box = this.el.getBoundingClientRect();
      this.point(event.clientX - box.left);
    };
    this.el.addEventListener("pointermove", move);
    this.el.addEventListener("pointerdown", move);
    this.el.addEventListener("pointerleave", () => this.leave());
  }

  set(data) {
    this.data = data;
    this.redraw();
  }

  redraw() {
    this.width = this.el.clientWidth;
    this.height = this.el.clientHeight;
    if (this.width < 40 || this.height < 40) return;
    this.svg.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
    this.svg.replaceChildren();
    this.leave();
    this.draw();
  }

  frame(low, high) {
    const r = rem();
    const ticks = niceTicks(low, high, Math.max(2, Math.min(5, Math.floor(this.height / (r * 3)))));
    const labels = ticks.map((v) => tickText(this.data.unsigned ? Math.abs(v) : v, ticks));
    this.left = Math.max(...labels.map((l) => l.length)) * r * 0.5 + r * 0.7;
    this.right = this.width - r * 0.6;
    this.top = r * 1.3;
    this.bottom = this.height - r * 1.6;
    const [min, max] = [ticks[0], ticks.at(-1)];
    this.y = (v) => this.bottom - ((v - min) / (max - min)) * (this.bottom - this.top);
    ticks.forEach((v, i) => {
      this.svg.append(
        s("line", { class: v === 0 && min < 0 ? "zero" : "rule", x1: this.left, x2: this.right, y1: this.y(v), y2: this.y(v) }),
        s("text", { x: this.left - r * 0.5, y: this.y(v) + r * 0.3, "text-anchor": "end" }, labels[i]));
    });
    if (this.data.unit) this.svg.append(s("text", { x: this.left, y: r * 0.75 }, this.data.unit));
    this.axis = [min, max];
  }

  showTip(x, title, rows) {
    this.tip.replaceChildren(h("b", null, title), ...rows.map(([label, value]) => h("span", null, label, h("em", { style: "font-style:normal;font-weight:600" }, value))));
    this.tip.hidden = false;
    const wide = this.tip.offsetWidth;
    this.tip.style.left = `${x + wide + 20 > this.width ? Math.max(0, x - wide - 12) : x + 12}px`;
    this.cursor?.remove();
    this.cursor = s("line", { class: "cursor", x1: x, x2: x, y1: this.top, y2: this.bottom });
    this.svg.append(this.cursor);
  }

  leave() {
    this.tip.hidden = true;
    this.cursor?.remove();
  }

  message(text) {
    this.svg.append(s("text", { x: this.width / 2, y: this.height / 2, "text-anchor": "middle" }, text));
  }
}

// data: {t0, t1, t[], gap, unit, digits, floor?, ceil?, band?[low, high],
//        spans?[{from, to, color}], lines[{label, color, values, area?, low?, high?}]}
export class LineChart extends Chart {
  draw() {
    const d = this.data;
    const values = d.lines.flatMap((l) => [...l.values, ...(l.low || []), ...(l.high || [])]).filter((v) => v !== null);
    if (!values.length) return this.message(d.empty || "No readings in this range yet");
    let low = Math.min(...values, d.floor ?? Infinity);
    let high = Math.max(...values, d.ceil ?? -Infinity);
    if (d.floor === undefined) low -= (high - low) * 0.05;
    this.frame(low, high);
    const x = (t) => this.left + ((t - d.t0) / (d.t1 - d.t0)) * (this.right - this.left);
    this.x = x;
    const clampX = (t) => Math.min(this.right, Math.max(this.left, x(t)));

    if (d.band) {
      const [a, b] = d.band.map((v) => this.y(Math.min(this.axis[1], Math.max(this.axis[0], v))));
      this.svg.prepend(s("rect", { x: this.left, width: this.right - this.left, y: b, height: Math.max(0, a - b), fill: "var(--normal)" }));
    }
    for (const mark of d.spans || []) {
      const from = clampX(mark.from), to = clampX(mark.to);
      this.svg.prepend(s("rect", { x: from, width: Math.max(2, to - from), y: this.top, height: this.bottom - this.top, fill: `var(--${mark.color})`, opacity: 0.22 }));
    }
    let lastLabel = -Infinity;
    for (const [t, text] of timeTicks(d.t0, d.t1, this.right - this.left)) {
      const px = x(t);
      const half = text.length * rem() * 0.24;
      if (px - half < 0 || px + half > this.width || px - half < lastLabel + 6) continue;
      lastLabel = px + half;
      this.svg.append(s("text", { x: px, y: this.height - rem() * 0.3, "text-anchor": "middle" }, text));
    }

    for (const line of d.lines) {
      for (const run of this.runs(line.values, line.strict)) {
        const path = run.map((i, n) => `${n ? "L" : "M"}${x(d.t[i]).toFixed(1)} ${this.y(line.values[i]).toFixed(1)}`).join("");
        if (line.base) {
          const back = [...run].reverse().map((i) => `L${x(d.t[i]).toFixed(1)} ${this.y(line.base[i]).toFixed(1)}`).join("");
          this.svg.append(s("path", { d: `${path}${back}Z`, fill: `var(--${line.color})`, opacity: 0.45 }));
        }
        if (line.low) {
          const up = run.map((i, n) => `${n ? "L" : "M"}${x(d.t[i]).toFixed(1)} ${this.y(line.high[i] ?? line.values[i]).toFixed(1)}`).join("");
          const down = [...run].reverse().map((i) => `L${x(d.t[i]).toFixed(1)} ${this.y(line.low[i] ?? line.values[i]).toFixed(1)}`).join("");
          this.svg.append(s("path", { d: `${up}${down}Z`, fill: `var(--${line.color})`, opacity: 0.25 }));
        }
        if (line.area) {
          const base = this.y(Math.max(0, this.axis[0]));
          this.svg.append(s("path", { d: `${path}L${x(d.t[run.at(-1)]).toFixed(1)} ${base}L${x(d.t[run[0]]).toFixed(1)} ${base}Z`, fill: `var(--${line.color})`, opacity: 0.14 }));
        }
        if (run.length === 1) {
          this.svg.append(s("circle", { cx: x(d.t[run[0]]), cy: this.y(line.values[run[0]]), r: 3, fill: `var(--${line.color})` }));
        } else {
          this.svg.append(s("path", { d: path, fill: "none", stroke: `var(--${line.color})`, "stroke-width": Math.max(2, rem() * 0.15), "stroke-linejoin": "round" }));
        }
      }
    }
  }

  // Break the line where readings are missing instead of drawing across the hole.
  runs(values, strict) {
    const { t, gap } = this.data;
    const out = [];
    let run = [];
    let last = null;
    values.forEach((v, i) => {
      if (v === null) {
        if (strict && run.length) { out.push(run); run = []; }
        return;
      }
      if (last !== null && t[i] - last > gap) { out.push(run); run = []; }
      run.push(i);
      last = t[i];
    });
    if (run.length) out.push(run);
    return out;
  }

  point(px) {
    const d = this.data;
    if (!d?.t.length || !this.x) return;
    const t = d.t0 + ((px - this.left) / (this.right - this.left)) * (d.t1 - d.t0);
    let best = 0;
    d.t.forEach((v, i) => { if (Math.abs(v - t) < Math.abs(d.t[best] - t)) best = i; });
    if (Math.abs(d.t[best] - t) > d.gap * 2) return this.leave();
    const long = d.t1 - d.t0 > 86400 * 1.5;
    const title = long ? when(d.t[best], { weekday: "short", month: "short", day: "numeric", hour: "numeric" }) : clock(d.t[best]);
    this.showTip(this.x(d.t[best]), title, d.lines.filter((l) => l.values[best] !== null)
      .map((l) => [l.label, `${num((l.shown || l.values)[best], d.digits)} ${d.suffix ?? d.unit}`]));
  }
}

// data: {labels[], titles?[], unit, format(v), stacked?, bars[{label, color, values}],
//        line?{label, color, values}, faded?(i), pick?(i)}
export class BarChart extends Chart {
  constructor(label) {
    super(label);
    this.el.addEventListener("click", (event) => {
      if (!this.data?.pick) return;
      const i = this.index(event.clientX - this.el.getBoundingClientRect().left);
      if (this.data.bars.some((b) => b.values[i] !== null)) {
        event.preventDefault();
        this.data.pick(i);
      }
    });
  }

  draw() {
    const d = this.data;
    const count = d.labels.length;
    const sums = d.labels.map((_, i) => d.stacked ? d.bars.reduce((t, b) => t + (b.values[i] || 0), 0) : null);
    const values = [...(d.stacked ? sums : d.bars.flatMap((b) => b.values)), ...(d.line?.values || [])].filter((v) => v !== null);
    if (!d.bars.some((b) => b.values.some((v) => v !== null)) && !(d.line?.values.some((v) => v !== null))) {
      return this.message(d.empty || "No data for this period");
    }
    this.frame(Math.min(0, ...values), Math.max(0.1, ...values));
    this.slot = (this.right - this.left) / count;
    const wide = Math.max(2, Math.min(this.slot * 0.72, rem() * 5));
    const zero = this.y(0);
    for (let i = 0; i < count; i += 1) {
      const mid = this.left + this.slot * (i + 0.5);
      let level = 0;
      d.bars.forEach((bar) => {
        const v = bar.values[i];
        if (!v) return;
        const from = d.stacked ? this.y(level) : zero;
        const to = this.y(d.stacked ? level + v : v);
        level += v;
        this.svg.append(s("rect", { x: mid - wide / 2, width: wide, y: Math.min(from, to), height: Math.max(1, Math.abs(from - to)), rx: Math.min(3, wide / 5), fill: `var(--${bar.color})`, opacity: d.faded?.(i) ? 0.45 : 1 }));
      });
    }
    if (d.line) {
      const points = d.line.values.map((v, i) => v === null ? null : `${this.left + this.slot * (i + 0.5)} ${this.y(v)}`).filter(Boolean);
      if (points.length > 1) this.svg.append(s("path", { d: `M${points.join("L")}`, fill: "none", stroke: `var(--${d.line.color})`, "stroke-width": Math.max(2, rem() * 0.17), "stroke-linejoin": "round" }));
    }
    const longest = Math.max(...d.labels.map((l) => l.length)) * rem() * 0.5 + rem() * 0.6;
    const every = Math.ceil(longest / this.slot);
    d.labels.forEach((text, i) => {
      // Count back from the end so today is always labelled.
      if ((d.fromStart ? i : count - 1 - i) % every) return;
      const half = text.length * rem() * 0.24;
      const px = Math.min(this.width - half, this.left + this.slot * (i + 0.5));
      this.svg.append(s("text", { x: px, y: this.height - rem() * 0.3, "text-anchor": "middle" }, text));
    });
  }

  index(px) {
    return Math.min(this.data.labels.length - 1, Math.max(0, Math.floor((px - this.left) / this.slot)));
  }

  point(px) {
    const d = this.data;
    if (!d || !this.slot) return;
    const i = this.index(px);
    const rows = [...d.bars, ...(d.line ? [d.line] : [])].filter((b) => b.values[i] !== null)
      .map((b) => [b.label, d.format(b.values[i])]);
    if (!rows.length) rows.push(["No data", ""]);
    this.showTip(this.left + this.slot * (i + 0.5), (d.titles || d.labels)[i], rows);
  }
}
