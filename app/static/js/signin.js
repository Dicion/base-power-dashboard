// The first thing a new dashboard shows: sign in to Base, or look at the demo instead.

import { fill, h } from "./ui.js";

const SKIPPED = "base-power-demo", MAILED = "base-power-code-sent";

// Looking at the demo is this device's choice, so it is only asked once here.
export const skipped = () => Boolean(localStorage.getItem(SKIPPED));

// Kept while the page is open. A phone may reload it while someone is off reading their email.
const mailed = {
  get() { try { return JSON.parse(sessionStorage.getItem(MAILED)); } catch { return null; } },
  set(value) { value ? sessionStorage.setItem(MAILED, JSON.stringify(value)) : sessionStorage.removeItem(MAILED); },
};

export function signin(ctx) {
  const first = ctx.summary.sign_in === "first";
  const body = h("div.steps");
  const message = h("p.trouble", { role: "alert" });
  const leave = h("button.button", { type: "button" }, first ? "Look around with demo data" : "Back to the dashboard");
  leave.addEventListener("click", () => {
    if (first) localStorage.setItem(SKIPPED, "1");
    location.hash = "overview";
  });
  const other = h("div.other", null,
    first && h("p", null, "Not ready, or just curious? Everything works with made-up numbers too. You can sign in later from the top of any page."),
    leave);

  let busy = false;
  async function doing(button, words, work) {
    if (busy) return;
    busy = true;
    const before = button.textContent;
    button.disabled = true;
    button.textContent = words;
    message.textContent = "";
    try {
      await work();
    } catch (error) {
      message.textContent = error.name === "TypeError" ? "Lost contact with the dashboard. Try again" : error.message;
    }
    busy = false;
    button.disabled = false;
    button.textContent = before;
  }

  const box = (label, props) => {
    const input = h("input", { id: "sign-in-box", required: true, autocapitalize: "none", spellcheck: "false", ...props });
    return { input, el: h("div.big-field", null, h("label", { for: "sign-in-box" }, label), input) };
  };
  const form = (submit, ...children) => {
    const el = h("form", { novalidate: true }, ...children);
    el.addEventListener("submit", (event) => { event.preventDefault(); submit(); });
    return el;
  };
  const send = async (email) => {
    const { id } = await ctx.post("sign-in", { email });
    mailed.set({ id, email });
    askCode();
  };

  function askEmail(value = "") {
    const email = box("Email address of your Base account", { type: "email", autocomplete: "email", maxlength: 200 });
    email.input.value = value;
    const go = h("button.button.save", { type: "submit" }, "Email me a code");
    fill(body,
      h("p", null, "There is no password. Base emails you a code instead."),
      form(() => doing(go, "Asking Base", () => send(email.input.value.trim())), email.el, go));
  }

  function askCode() {
    const { id, email } = mailed.get();
    const code = box("Code from the email", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", maxlength: 12 });
    const go = h("button.button.save", { type: "submit" }, "Sign in");
    const again = h("button.link", { type: "button" }, "Send a new code");
    const change = h("button.link", { type: "button" }, "Use another email");
    const enter = (button, home) => doing(button, "Signing in", async () => {
      const started = ctx.summary.health.started;
      const answer = await ctx.post("sign-in/code", { id, code: code.input.value, home });
      if (answer.homes) return askHome(answer.homes, enter);
      mailed.set(null);
      await begin(started);
    });
    again.addEventListener("click", () => doing(again, "Sending", async () => {
      await send(email);
      message.textContent = "";
    }));
    change.addEventListener("click", () => { mailed.set(null); message.textContent = ""; askEmail(email); });
    fill(body,
      h("p", null, "Base sent a code to ", h("strong", null, email), ". It can take a minute. If it does not come, look in your spam."),
      form(() => enter(go), code.el, go),
      h("div.links", null, again, change));
    code.input.focus();
  }

  function askHome(homes, enter) {
    fill(body, h("p", null, "Your account has more than one home. Which one is this dashboard for?"),
      h("div.homes", null, homes.map((name, index) => {
        const button = h("button.button", { type: "button" }, name);
        button.addEventListener("click", () => enter(button, index));
        return button;
      })));
  }

  // The server starts over with the new login, which takes a second or two.
  async function begin(started) {
    other.hidden = true;
    fill(body, h("p.done", { role: "status" }, "Signed in. Getting your data."));
    for (let tries = 0; tries < 60; tries += 1) {
      await new Promise((later) => setTimeout(later, 1000));
      const health = await ctx.get("health").catch(() => null);
      if (health && health.started !== started) {
        location.hash = "overview";
        location.reload();
        return;
      }
    }
    fill(body, h("p", null, "You are signed in, but the dashboard has not come back. Restart it, then reload this page."));
  }

  mailed.get() ? askCode() : askEmail();
  return {
    el: h("div.sign-in", null, h("section.panel", null,
      h("h2", null, first ? "Connect your battery" : "Sign in to Base again"),
      h("p", null, first ? "Sign in to Base to see your own home here."
        : "Base has ended this dashboard's sign-in, so nothing new is coming in. Your history and settings are safe."),
      body, message,
      h("p.note", null, "Your login stays on the computer this runs on. The dashboard only reads from Base, and cannot control the battery."),
      other)),
  };
}
