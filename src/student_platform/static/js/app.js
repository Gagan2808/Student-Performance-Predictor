// Student Platform single-page app (no build step, no third-party code).
// All DOM is created with h() - user data is always inserted as text, never as HTML.
import * as pwa from "./pwa.js";  // first: it also adds compatibility helpers for older browsers
import { hbar, line, vbar } from "./charts.js";

const app = document.getElementById("app");
const nav = document.getElementById("nav");
const banner = document.getElementById("banner");
const menuToggle = document.getElementById("menu-toggle");
const state = { user: null, config: null, schema: null, unread: 0, lastNotifiedId: 0, polling: false };

// ---------------------------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------------------------
function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

// Android app "on this phone" mode: the same API, answered by the app's built-in engine and private database.
const localApi = () => (window.StudentPlatformNative && window.StudentPlatformNative.isLocal && window.StudentPlatformNative.isLocal()
  ? window.StudentPlatformNative : null);

async function api(method, path, body, { raw = false, form = false } = {}) {
  const local = localApi();
  if (local) {
    if (raw || form) throw new ApiError("This feature needs a school server.", 400);
    const res = JSON.parse(local.localApi(method, path, body === undefined ? "" : JSON.stringify(body)));
    if (res.status >= 400) throw new ApiError((res.body && res.body.detail) || `Request failed (${res.status}).`, res.status);
    return res.status === 204 ? null : res.body;
  }
  const headers = { "X-Requested-With": "XMLHttpRequest" };
  let payload;
  if (form) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload, credentials: "same-origin" });
  } catch {
    throw new ApiError("Can't reach the server. Check your internet connection and try again.", 0);
  }
  if (raw && res.ok) return res;
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON */ }
  if (!res.ok) {
    const msg = (data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)))
      || `Request failed (${res.status}).`;
    if (res.status === 401 && state.user && !path.startsWith("/api/auth/")) {
      state.user = null;
      toast("Your session has ended. Please log in again.", true);
      go("#/login");
    }
    throw new ApiError(msg, res.status);
  }
  return data;
}

function toast(message, isError = false) {
  const t = h("div", { class: `toast${isError ? " error" : ""}`, role: isError ? "alert" : "status" }, message);
  const box = document.getElementById("toasts");
  box.append(t);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(() => t.remove(), 5000);
}

function go(hash) { if (location.hash === hash) render(); else location.hash = hash; }

const fmtDate = (iso) => new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z")
  .toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const fmtDay = (iso) => new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z")
  .toLocaleDateString(undefined, { day: "numeric", month: "short" });
const pct = (v) => `${Math.round(v * 100)}%`;

const RISK = {
  at_risk: { cls: "bad", label: "At risk", text: "More likely to fail than pass. Early support will help." },
  borderline: { cls: "warn", label: "Borderline", text: "Passing is likely but not certain." },
  on_track: { cls: "good", label: "On track", text: "Very likely to pass." },
};
const riskOf = (p) => (p < 0.5 ? "at_risk" : p < 0.75 ? "borderline" : "on_track");
const badge = (cls, text) => h("span", { class: `badge badge-${cls}` }, text);
const statusBadge = (s) => badge({ HEALTHY: "good", FIXED: "info", WARNING: "warn", ERROR: "bad" }[s] || "neutral", s);

function page(title, subtitle, ...actions) {
  const head = h("div", { class: "page-head" },
    h("div", {}, h("h1", { tabindex: "-1" }, title), subtitle ? h("p", { class: "muted" }, subtitle) : null),
    actions.length ? h("div", { class: "actions" }, ...actions) : null);
  return head;
}

function stat(label, value, hint) {
  return h("div", { class: "card stat" }, h("div", { class: "label" }, label),
    h("div", { class: "value" }, value ?? "–"), hint ? h("div", { class: "hint" }, hint) : null);
}

function setBusy(button, busy, busyText) {
  if (busy) {
    button.dataset.label = button.textContent;
    button.disabled = true;
    button.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), busyText || "Please wait…");
  } else {
    button.disabled = false;
    button.textContent = button.dataset.label || button.textContent;
  }
}

function field(label, input, { hint, id } = {}) {
  const fid = id || input.id || `f-${Math.random().toString(36).slice(2, 8)}`;
  input.id = fid;
  const hintEl = hint ? h("div", { class: "hint", id: `${fid}-hint` }, hint) : null;
  if (hintEl) input.setAttribute("aria-describedby", hintEl.id);
  return h("div", { class: "field" }, h("label", { for: fid }, label), input, hintEl);
}

function formError(form, message) {
  let box = form.querySelector(".form-error");
  if (!message) { box?.remove(); return; }
  if (!box) { box = h("div", { class: "form-error", role: "alert" }); form.prepend(box); }
  box.textContent = message;
  box.scrollIntoView({ block: "nearest" });
}

// Run an async action from a form: busy button, error box, no double submits.
function onSubmit(form, handler, busyText) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = form.querySelector("button[type=submit]");
    if (button?.disabled) return;
    formError(form, null);
    if (button) setBusy(button, true, busyText);
    try { await handler(new FormData(form)); }
    catch (err) { formError(form, err.message || "Something went wrong."); }
    finally { if (button && button.isConnected) setBusy(button, false); }
  });
}

function confirmDialog(title, message, confirmText = "Confirm", danger = false, extra = null) {
  return new Promise((resolve) => {
    const dlg = h("dialog", { "aria-labelledby": "dlg-title" },
      h("h2", { id: "dlg-title" }, title), h("p", {}, message), extra,
      h("div", { class: "actions" },
        h("button", { class: `btn ${danger ? "btn-danger" : "btn-primary"}`, value: "ok" }, confirmText),
        h("button", { class: "btn btn-secondary", value: "cancel" }, "Cancel")));
    dlg.addEventListener("click", (e) => {
      if (e.target.tagName === "BUTTON") { dlg.close(e.target.value); }
    });
    dlg.addEventListener("close", () => { resolve(dlg.returnValue === "ok"); dlg.remove(); });
    document.body.append(dlg);
    dlg.showModal();
  });
}

// ---------------------------------------------------------------------------------------------
// navigation
// ---------------------------------------------------------------------------------------------
const BELL_SVG = '<svg viewBox="0 0 24 24" width="20" height="20"><path d="M12 22a2.5 2.5 0 0 0 2.4-2h-4.8a2.5 2.5 0 0 0 2.4 2Zm7-6V11a7 7 0 0 0-5-6.7V3.5a2 2 0 0 0-4 0v.8A7 7 0 0 0 5 11v5l-2 2v1h18v-1l-2-2Z" fill="currentColor"/></svg>';

function updateBell() {
  const count = document.getElementById("bell-count");
  const bell = document.getElementById("bell");
  if (!count || !bell) return;
  count.hidden = !state.unread;
  count.textContent = state.unread > 9 ? "9+" : String(state.unread);
  bell.setAttribute("aria-label", state.unread ? `Notifications, ${state.unread} unread` : "Notifications");
}

async function pollNotifications(initial = false) {
  if (!state.user) return;
  try {
    const r = await api("GET", "/api/notifications/unread-count");
    state.unread = r.unread;
    updateBell();
    const latest = r.latest;
    // System notification only for messages that arrive while the site is open (the Android app does its own).
    if (!initial && latest && latest.id > state.lastNotifiedId && pwa.nativeApp()?.platform !== "android") {
      pwa.systemNotify(latest.title, latest.body, latest.link || "#/notifications");
    }
    if (latest) state.lastNotifiedId = Math.max(state.lastNotifiedId, latest.id);
  } catch { /* offline or logged out; try again later */ }
}

function startPolling() {
  if (state.polling || localApi()) return;  // no server notifications in on-phone mode
  state.polling = true;
  pollNotifications(true);
  setInterval(() => { if (document.visibilityState === "visible") pollNotifications(); }, 60000);
}

function renderNav(route) {
  const links = [];
  const link = (href, text, cls) => h("a", { href, class: cls, "aria-current": route === href.slice(1) ? "page" : false }, text);
  // Inside the Android/Windows app the "Download app" link would point at itself, so it's hidden there.
  const download = pwa.nativeApp() ? null : link("#/download", "Download app", "nav-download");
  const onPhone = state.user && state.user.local;
  if (state.user) {
    links.push(link("#/dashboard", "Dashboard"), link("#/predict", "New prediction"), link("#/history", "My history"),
      link("#/insights", "How it works"),
      // AI Brain add-on. Not added to the admin menu, which is already full (admins open it at #/ai).
      state.user.role === "admin" ? null : link("#/ai", "AI Brain"));
    if (state.user.role === "admin") {
      links.push(h("span", { class: "nav-sep", "aria-hidden": "true" }), link("#/admin", "Admin"),
        link("#/admin/students", "Students"), link("#/admin/system", "System"), link("#/admin/apps", "Apps"));
    }
    const icon = h("span", { "aria-hidden": "true" });
    icon.innerHTML = BELL_SVG;  // fixed markup, no user data
    const bell = h("a", { href: "#/notifications", class: "bell", id: "bell", "aria-label": "Notifications",
      "aria-current": route === "/notifications" ? "page" : false }, icon, h("span", { class: "count", id: "bell-count", hidden: true }));
    links.push(h("span", { class: "nav-sep", "aria-hidden": "true" }), download, onPhone ? null : bell,
      link("#/profile", state.user.full_name.split(" ")[0]),
      onPhone ? null : h("button", { class: "linklike", type: "button", onclick: logout }, "Log out"));
  } else {
    links.push(download, link("#/login", "Log in"), link("#/register", "Create account"));
  }
  nav.replaceChildren(...links.filter(Boolean));
  updateBell();
  menuToggle.hidden = false;
  nav.classList.remove("open");
  menuToggle.setAttribute("aria-expanded", "false");
}
menuToggle.addEventListener("click", () => {
  const open = nav.classList.toggle("open");
  menuToggle.setAttribute("aria-expanded", String(open));
});

function renderBanner() {
  const text = state.config?.announcement;
  banner.hidden = !text;
  banner.textContent = text || "";
}

async function logout() {
  try { await api("POST", "/api/auth/logout"); } catch { /* already logged out */ }
  state.user = null;
  toast("You have been logged out.");
  go("#/login");
}

// ---------------------------------------------------------------------------------------------
// public pages
// ---------------------------------------------------------------------------------------------
function authCard(title, sub, ...content) {
  return h("div", { class: "auth-wrap" }, h("div", { class: "card" },
    h("h1", { tabindex: "-1" }, title), sub ? h("p", { class: "sub" }, sub) : null, ...content));
}

function viewLogin() {
  const form = h("form", { novalidate: true },
    field("Email", h("input", { type: "email", name: "email", autocomplete: "email", required: true })),
    field("Password", h("input", { type: "password", name: "password", autocomplete: "current-password", required: true })),
    h("button", { class: "btn btn-primary btn-block", type: "submit" }, "Log in"));
  onSubmit(form, async (fd) => {
    if (!fd.get("email") || !fd.get("password")) throw new Error("Enter your email and password.");
    state.user = await api("POST", "/api/auth/login", { email: fd.get("email").trim(), password: fd.get("password") });
    toast(`Welcome back, ${state.user.full_name.split(" ")[0]}!`);
    go(state.user.role === "admin" ? "#/admin" : "#/dashboard");
  }, "Logging in…");
  return authCard("Log in", "Track your progress and see what helps you most.", form,
    h("div", { class: "auth-links" }, h("a", { href: "#/forgot" }, "Forgot password?"),
      h("a", { href: "#/register" }, "Create an account")),
    pwa.nativeApp() ? null : h("p", { class: "muted small section-gap" }, "Prefer an app? ",
      h("a", { href: "#/download" }, "Download the Student Platform app")));
}

function viewRegister() {
  if (state.config && !state.config.registration_open) {
    return authCard("Registration closed", null,
      h("p", {}, "New accounts can't be created right now. Please contact your school or teacher."),
      h("a", { class: "btn btn-secondary btn-block", href: "#/login" }, "Back to log in"));
  }
  const form = h("form", { novalidate: true },
    field("Full name", h("input", { type: "text", name: "full_name", autocomplete: "name", required: true, maxlength: 120 })),
    field("Email", h("input", { type: "email", name: "email", autocomplete: "email", required: true })),
    field("Password", h("input", { type: "password", name: "password", autocomplete: "new-password", required: true, minlength: 8 }),
      { hint: "At least 8 characters, with a letter and a number." }),
    h("div", { class: "grid grid-2" },
      field("School (optional)", h("input", { type: "text", name: "school", maxlength: 120, autocomplete: "organization" })),
      field("Class (optional)", h("input", { type: "text", name: "class_name", maxlength: 60 }))),
    h("button", { class: "btn btn-primary btn-block", type: "submit" }, "Create account"));
  onSubmit(form, async (fd) => {
    const body = Object.fromEntries([...fd.entries()].map(([k, v]) => [k, String(v).trim()]));
    if (body.full_name.length < 2) throw new Error("Please enter your full name.");
    if (!body.email.includes("@")) throw new Error("Please enter a valid email address.");
    body.password = fd.get("password");
    state.user = await api("POST", "/api/auth/register", body);
    toast("Account created. Welcome!");
    go("#/dashboard");
  }, "Creating account…");
  return authCard("Create your account", "Free for students. Your data is private to you.", form,
    h("div", { class: "auth-links" }, h("span", { class: "muted" }, "Already registered?"), h("a", { href: "#/login" }, "Log in")));
}

function viewForgot() {
  const form = h("form", { novalidate: true },
    field("Email", h("input", { type: "email", name: "email", autocomplete: "email", required: true })),
    h("button", { class: "btn btn-primary btn-block", type: "submit" }, "Send reset link"));
  onSubmit(form, async (fd) => {
    const res = await api("POST", "/api/auth/forgot-password", { email: String(fd.get("email")).trim() });
    const devNote = state.config && !state.config.email_enabled && state.config.environment !== "production"
      ? " (Development mode: the email is saved in logs/outbox.log on the server.)" : "";
    form.replaceWith(h("div", { class: "form-ok", role: "status" }, res.message + devNote));
  }, "Sending…");
  return authCard("Forgot your password?", "Enter your email and we'll send you a reset link.", form,
    h("div", { class: "auth-links" }, h("a", { href: "#/login" }, "Back to log in")));
}

function viewReset(params) {
  const token = params.get("token") || "";
  if (!token) {
    return authCard("Reset link missing", null, h("p", {}, "Open the link from your email, or request a new one."),
      h("a", { class: "btn btn-primary btn-block", href: "#/forgot" }, "Request a new link"));
  }
  const form = h("form", { novalidate: true },
    field("New password", h("input", { type: "password", name: "password", autocomplete: "new-password", required: true }),
      { hint: "At least 8 characters, with a letter and a number." }),
    field("Repeat new password", h("input", { type: "password", name: "password2", autocomplete: "new-password", required: true })),
    h("button", { class: "btn btn-primary btn-block", type: "submit" }, "Set new password"));
  onSubmit(form, async (fd) => {
    if (fd.get("password") !== fd.get("password2")) throw new Error("The two passwords don't match.");
    const res = await api("POST", "/api/auth/reset-password", { token, password: fd.get("password") });
    toast(res.message);
    go("#/login");
  }, "Saving…");
  return authCard("Choose a new password", null, form);
}

// ---------------------------------------------------------------------------------------------
// student pages
// ---------------------------------------------------------------------------------------------
async function viewDashboard() {
  const d = await api("GET", "/api/dashboard");
  const first = d.user.full_name.split(" ")[0];
  const root = h("div", {}, page(`Hi, ${first}`, "Your personal progress overview.",
    h("a", { class: "btn btn-primary", href: "#/predict" }, "New prediction")));
  if (!d.prediction_count) {
    root.append(h("div", { class: "card empty" },
      h("h2", {}, "Start with your first prediction"),
      h("p", {}, "Enter your study habits and results. You'll get a predicted score, your chance of passing and the changes that would help most."),
      h("a", { class: "btn btn-primary", href: "#/predict" }, "Make a prediction")));
    return root;
  }
  const risk = RISK[d.latest_risk];
  root.append(h("div", { class: "grid grid-4" },
    stat("Latest predicted score", d.latest.predicted_score.toFixed(1), `Grade ${d.latest.predicted_grade}`),
    stat("Chance of passing", pct(d.latest.pass_probability), risk.label),
    stat("Average score", d.average_score?.toFixed(1), `${d.prediction_count} prediction${d.prediction_count === 1 ? "" : "s"}`),
    stat("Best score", d.best_score?.toFixed(1))));
  root.append(h("div", { class: `callout callout-${risk.cls}`, role: "status" },
    badge(risk.cls, risk.label), " ", risk.text));
  const chart = h("div", { class: "chart-box" });
  root.append(h("div", { class: "card section-gap" },
    h("h2", {}, "Predicted score over time"),
    h("p", { class: "muted small" }, "Your last 20 predictions. The dashed line is the pass mark (50)."), chart));
  requestAnimationFrame(() => line(chart, d.trend.map((t) => ({ label: fmtDay(t.created_at), value: t.predicted_score })),
    { label: "Predicted score over time", reference: { value: 50, label: "Pass mark" } }));
  return root;
}

async function loadSchema() {
  if (!state.schema) state.schema = await api("GET", "/api/model/schema");
  return state.schema;
}

const DEFAULTS = {
  study_hours_per_week: 12, attendance_pct: 85, previous_score: 65, sleep_hours: 7, assignments_completed_pct: 80,
  tutoring_sessions_per_month: 1, parental_education: "High School", motivation_level: "Medium", internet_access: "Yes",
  extracurricular: "No",
};
const STEP = { sleep_hours: 0.5, study_hours_per_week: 0.5, tutoring_sessions_per_month: 1 };
const HINTS = {
  study_hours_per_week: "Outside class, in a typical week.",
  previous_score: "Your most recent exam result out of 100.",
  tutoring_sessions_per_month: "Extra help sessions in a month.",
};

function predictionForm(schema, initial) {
  const form = h("form", { novalidate: true });
  const grid = h("div", { class: "grid grid-2" });
  for (const [name, spec] of Object.entries(schema.numeric)) {
    const step = STEP[name] ?? 1;
    const value = initial[name];
    const range = h("input", { type: "range", min: spec.min, max: spec.max, step, value, "aria-label": `${spec.label} slider`, tabindex: "-1" });
    const num = h("input", { type: "number", name, min: spec.min, max: spec.max, step, value, required: true, inputmode: "decimal" });
    range.addEventListener("input", () => { num.value = range.value; });
    num.addEventListener("input", () => { range.value = num.value; });
    const wrap = field(spec.label, num, { hint: `${HINTS[name] ? HINTS[name] + " " : ""}Range ${spec.min}–${spec.max}.` });
    wrap.insertBefore(h("div", { class: "range-row" }, range, num), wrap.querySelector(".hint"));
    grid.append(wrap);
  }
  for (const [name, spec] of Object.entries(schema.categorical)) {
    grid.append(h("fieldset", {}, h("legend", {}, spec.label),
      h("div", { class: "seg" }, spec.options.map((opt) =>
        h("label", {}, h("input", { type: "radio", name, value: opt, checked: initial[name] === opt }), opt)))));
  }
  form.append(grid,
    field("Name this prediction (optional)", h("input", { type: "text", name: "label", maxlength: 80, placeholder: "e.g. Term 1 maths" })),
    h("div", { class: "actions" }, h("button", { class: "btn btn-primary", type: "submit" }, "Predict and save")));
  return form;
}

function readInputs(form, schema) {
  const fd = new FormData(form);
  const body = {};
  for (const [name, spec] of Object.entries(schema.numeric)) {
    const raw = fd.get(name);
    const v = Number(raw);
    if (raw === "" || Number.isNaN(v) || v < spec.min || v > spec.max) {
      form.querySelector(`[name=${name}]`).setAttribute("aria-invalid", "true");
      throw new Error(`${spec.label} must be between ${spec.min} and ${spec.max}.`);
    }
    form.querySelector(`[name=${name}]`).removeAttribute("aria-invalid");
    body[name] = v;
  }
  for (const name of Object.keys(schema.categorical)) body[name] = fd.get(name);
  return body;
}

function resultPanel(res) {
  const risk = RISK[res.risk_level];
  const whatIf = h("div", { class: "chart-box" });
  const panel = h("div", { class: "card", tabindex: "-1", id: "result" },
    h("h2", {}, "Your prediction"),
    h("div", { class: "result-hero" },
      stat("Predicted final score", `${res.predicted_score.toFixed(1)} / 100`),
      stat("Grade", res.predicted_grade),
      stat("Chance of passing", pct(res.pass_probability))),
    h("div", { class: `callout callout-${risk.cls}`, role: "status" }, badge(risk.cls, risk.label), " ", risk.text),
    h("h3", {}, "What would help most?"),
    h("p", { class: "muted small" }, "Predicted change in your score if you changed one habit, keeping everything else the same."),
    whatIf,
    h("p", { class: "muted small" }, "Predictions are estimates from a model (typical error about ±4 points), not guarantees."));
  requestAnimationFrame(() => {
    if (!res.what_if.length) { whatIf.append(h("p", { class: "muted" }, "You're already at the maximum for every habit we can adjust.")); return; }
    hbar(whatIf, res.what_if.map((w) => ({ label: `${w.label}: ${w.from} → ${w.to}`, value: w.score_change })),
      { label: "What-if analysis", diverging: res.what_if.some((w) => w.score_change < 0), format: (v) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}` });
  });
  return panel;
}

async function viewPredict(params) {
  const schema = await loadSchema();
  let initial = { ...DEFAULTS };
  const from = params.get("from");
  if (from) {
    try { initial = { ...initial, ...(await api("GET", `/api/predictions/${encodeURIComponent(from)}`)).inputs }; }
    catch { toast("Couldn't load that prediction; starting with defaults.", true); }
  }
  const form = predictionForm(schema, initial);
  const out = h("div", { class: "stack" });
  onSubmit(form, async () => {
    const body = readInputs(form, schema);
    body.label = String(new FormData(form).get("label") || "").trim();
    const res = await api("POST", "/api/predictions", body);
    out.replaceChildren(resultPanel(res));
    toast("Prediction saved to your history.");
    const panel = document.getElementById("result");
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
    panel.focus({ preventScroll: true });
  }, "Predicting…");
  return h("div", {}, page("New prediction", "Enter your current habits. Your result is saved privately to your history."),
    h("div", { class: "card" }, form), h("div", { class: "section-gap" }, out));
}

async function viewHistory(params) {
  const pageNo = Math.max(1, Number(params.get("page")) || 1);
  const data = await api("GET", `/api/predictions?page=${pageNo}&page_size=15`);
  const root = h("div", {}, page("My history", "Only you can see these predictions.",
    h("a", { class: "btn btn-primary", href: "#/predict" }, "New prediction")));
  if (!data.total) {
    root.append(h("div", { class: "card empty" }, h("p", {}, "No predictions yet."),
      h("a", { class: "btn btn-primary", href: "#/predict" }, "Make your first prediction")));
    return root;
  }
  const rows = data.items.map((p) => {
    const r = RISK[riskOf(p.pass_probability)];
    const del = h("button", { class: "btn btn-ghost btn-sm", type: "button" }, "Delete");
    del.addEventListener("click", async () => {
      if (!(await confirmDialog("Delete prediction?", "This can't be undone.", "Delete", true))) return;
      try { await api("DELETE", `/api/predictions/${p.id}`); toast("Prediction deleted."); render(); }
      catch (e) { toast(e.message, true); }
    });
    return h("tr", {},
      h("td", {}, fmtDate(p.created_at)), h("td", {}, p.label || h("span", { class: "muted" }, "—")),
      h("td", { class: "num" }, p.predicted_score.toFixed(1)), h("td", {}, p.predicted_grade),
      h("td", { class: "num" }, pct(p.pass_probability)), h("td", {}, badge(r.cls, r.label)),
      h("td", {}, h("a", { class: "btn btn-ghost btn-sm", href: `#/predict?from=${p.id}` }, "Reuse"), del));
  });
  root.append(h("div", { class: "table-wrap" }, h("table", {},
    h("thead", {}, h("tr", {}, ["Date", "Name", "Score", "Grade", "Pass chance", "Status", ""].map((t, i) =>
      h("th", { scope: "col", class: [2, 4].includes(i) ? "num" : "" }, t)))),
    h("tbody", {}, rows))));
  root.append(pager(data, pageNo, "#/history"));
  return root;
}

function pager(data, pageNo, base, extra = "") {
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  return h("div", { class: "pager" }, h("span", { class: "muted small" }, `Page ${pageNo} of ${pages} · ${data.total} total`),
    pageNo > 1 ? h("a", { class: "btn btn-secondary btn-sm", href: `${base}?page=${pageNo - 1}${extra}` }, "Previous") : null,
    pageNo < pages ? h("a", { class: "btn btn-secondary btn-sm", href: `${base}?page=${pageNo + 1}${extra}` }, "Next") : null);
}

async function viewInsights() {
  const [d, ex] = await Promise.all([api("GET", "/api/model/insights"), api("GET", "/api/model/explore")]);
  const reg = d.regression, clf = d.classification;
  const cvChart = h("div", { class: "chart-box" }), fiChart = h("div", { class: "chart-box" }), gradeChart = h("div", { class: "chart-box" });
  const cm = clf.test.confusion_matrix;
  const root = h("div", {}, page("How the predictions work", "The models behind your predictions, and how accurate they are."),
    d.dataset.synthetic ? h("div", { class: "callout callout-info" },
      "The models are trained on a synthetic (generated) dataset of 1,000 students with realistic patterns. Accuracy figures describe that data.") : null,
    h("div", { class: "grid grid-4" },
      stat("Score accuracy (R²)", reg.test.r2.toFixed(2), "1.0 would be perfect"),
      stat("Typical error", `±${reg.test.mae.toFixed(1)}`, "points, on unseen students"),
      stat("At-risk students found", pct(clf.test.fail_recall), "of students who failed"),
      stat("Pass rate in data", pct(d.dataset.pass_rate), `pass mark ${d.pass_mark}`)),
    h("div", { class: "grid grid-2 section-gap" },
      h("div", { class: "card" }, h("h2", {}, "What matters most"),
        h("p", { class: "muted small" }, "How much worse predictions get (in points) when the model can't use each factor."), fiChart),
      h("div", { class: "card" }, h("h2", {}, "Models compared"),
        h("p", { class: "muted small" }, `5-fold cross-validation error (lower is better). Chosen: ${reg.best_model}.`),
        h("div", { class: "legend" }, h("span", {}, h("span", { class: "sw sw-a" }), "Chosen"), h("span", {}, h("span", { class: "sw sw-muted" }), "Other candidates")),
        cvChart)),
    h("div", { class: "grid grid-2 section-gap" },
      h("div", { class: "card" }, h("h2", {}, "Grades in the dataset"), gradeChart),
      h("div", { class: "card" }, h("h2", {}, `Pass/fail check — ${clf.best_model}`),
        h("p", { class: "muted small" }, "Results on 200 students the model never saw."),
        h("div", { class: "table-wrap" }, h("table", {},
          h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", { class: "num" }, "Predicted fail"), h("th", { class: "num" }, "Predicted pass"))),
          h("tbody", {},
            h("tr", {}, h("th", { scope: "row" }, "Actually failed"), h("td", { class: "num" }, cm[0][0]), h("td", { class: "num" }, cm[0][1])),
            h("tr", {}, h("th", { scope: "row" }, "Actually passed"), h("td", { class: "num" }, cm[1][0]), h("td", { class: "num" }, cm[1][1]))))),
        h("p", { class: "muted small section-gap" },
          "The model is tuned to catch students at risk, so it sometimes flags students who go on to pass — better safe than sorry."))),
    exploreSection(ex),
    h("p", { class: "muted small section-gap" }, `Model trained ${fmtDate(d.trained_at)}.`));
  requestAnimationFrame(() => {
    hbar(fiChart, d.feature_importance.filter((f) => f.importance > 0.05).map((f) => ({ label: f.label, value: f.importance })),
      { label: "Feature importance", format: (v) => v.toFixed(2) });
    const cv = Object.entries(reg.cv).sort((a, b) => a[1].rmse_mean - b[1].rmse_mean);
    hbar(cvChart, cv.map(([n, r]) => ({ label: n, value: r.rmse_mean, tone: n === reg.best_model ? "a" : "muted" })),
      { label: "Cross-validation RMSE", format: (v) => v.toFixed(2) });
    vbar(gradeChart, Object.entries(d.dataset.grade_counts).map(([g, c]) => ({ label: g, value: c })), { label: "Students by grade" });
  });
  return root;
}

/** "Explore the data": how each factor relates to the final score (aggregates only, no individual records). */
function exploreSection(ex) {
  const select = h("select", { id: "explore-factor", "aria-label": "Factor to explore" },
    Object.keys(ex.features).map((f) => h("option", { value: f }, ex.labels[f])));
  const avgChart = h("div", { class: "chart-box" }), passChart = h("div", { class: "chart-box" });
  const draw = () => {
    const rows = ex.features[select.value];
    vbar(avgChart, rows.map((r) => ({ label: r.label, value: r.avg_score, display: r.avg_score.toFixed(1) })), { label: "Average final score by group" });
    vbar(passChart, rows.map((r) => ({ label: r.label, value: Math.round(r.pass_rate * 100), display: pct(r.pass_rate) })), { label: "Pass rate by group" });
  };
  select.addEventListener("change", draw);
  const corrChart = h("div", { class: "chart-box" }), histChart = h("div", { class: "chart-box" }), residChart = h("div", { class: "chart-box" });
  const q = ex.quality;
  const section = h("div", {},
    h("h2", { class: "section-gap" }, "Explore the data"),
    h("div", { class: "card section-gap" },
      h("div", { class: "toolbar" }, h("label", { for: "explore-factor" }, "Factor:"), select),
      h("div", { class: "grid grid-2" },
        h("div", {}, h("h3", {}, "Average final score"), avgChart),
        h("div", {}, h("h3", {}, "Pass rate"), passChart)),
      h("p", { class: "muted small" }, "Students are split into groups by the chosen factor (numbers: five equal-sized groups).")),
    h("div", { class: "grid grid-2 section-gap" },
      h("div", { class: "card" }, h("h2", {}, "Which factors move with the score"),
        h("p", { class: "muted small" }, "Correlation with the final score: +1 rises together, 0 unrelated, −1 opposite."), corrChart),
      h("div", { class: "card" }, h("h2", {}, "Final scores in the data"),
        h("p", { class: "muted small" }, `Number of students per 5-point band. Pass mark: ${ex.pass_mark}.`), histChart)),
    h("div", { class: "grid grid-2 section-gap" },
      h("div", { class: "card" }, h("h2", {}, "How far off are the predictions?"),
        h("p", { class: "muted small" }, `Actual minus predicted score for students the model never saw. ${ex.within_5_points_pct}% are within ±5 points.`), residChart),
      h("div", { class: "card" }, h("h2", {}, "Data quality"),
        h("dl", { class: "kv" },
          h("dt", {}, "Rows in the file"), h("dd", {}, q.rows.toLocaleString()),
          h("dt", {}, "Duplicates removed"), h("dd", {}, q.duplicate_rows),
          h("dt", {}, "Students used"), h("dd", {}, q.clean_rows.toLocaleString()),
          ...Object.entries(q.missing_labels).flatMap(([k, v]) => [h("dt", {}, `Missing: ${k}`), h("dd", {}, v)])),
        h("p", { class: "muted small section-gap" }, "Missing values are filled in automatically (typical value) before predicting."))));
  requestAnimationFrame(() => {
    draw();
    hbar(corrChart, ex.correlations.map((c) => ({ label: c.label, value: c.r })), { label: "Correlation with final score", diverging: true, format: (v) => v.toFixed(2) });
    vbar(histChart, ex.score_histogram.map((b) => ({ label: b.label, value: b.count })), { label: "Students by final score", showValues: false, everyNthLabel: 2 });
    vbar(residChart, ex.residual_histogram.map((b) => ({ label: b.label, value: b.count })), { label: "Prediction errors", showValues: false, everyNthLabel: 2 });
  });
  return section;
}

async function viewProfile() {
  const u = await api("GET", "/api/me");
  if (u.local) return localProfile(u);
  const profile = h("form", { novalidate: true },
    field("Full name", h("input", { type: "text", name: "full_name", value: u.full_name, required: true, maxlength: 120 })),
    field("Email", h("input", { type: "email", value: u.email, disabled: true }), { hint: "Contact an administrator to change your email." }),
    h("div", { class: "grid grid-2" },
      field("School", h("input", { type: "text", name: "school", value: u.school, maxlength: 120 })),
      field("Class", h("input", { type: "text", name: "class_name", value: u.class_name, maxlength: 60 }))),
    h("button", { class: "btn btn-primary", type: "submit" }, "Save changes"));
  onSubmit(profile, async (fd) => {
    state.user = await api("PATCH", "/api/me", Object.fromEntries([...fd.entries()].map(([k, v]) => [k, String(v).trim()])));
    renderNav(currentRoute().path);
    toast("Profile saved.");
  }, "Saving…");
  const pw = h("form", { novalidate: true },
    field("Current password", h("input", { type: "password", name: "current_password", autocomplete: "current-password", required: true })),
    field("New password", h("input", { type: "password", name: "new_password", autocomplete: "new-password", required: true }),
      { hint: "At least 8 characters, with a letter and a number." }),
    h("button", { class: "btn btn-primary", type: "submit" }, "Change password"));
  onSubmit(pw, async (fd) => {
    const res = await api("POST", "/api/me/password", { current_password: fd.get("current_password"), new_password: fd.get("new_password") });
    pw.reset();
    toast(res.message);
  }, "Saving…");
  const del = h("button", { class: "btn btn-danger", type: "button" }, "Delete my account");
  del.addEventListener("click", async () => {
    const pwInput = h("input", { type: "password", autocomplete: "current-password", id: "del-pw" });
    const ok = await confirmDialog("Delete your account?",
      "This permanently deletes your account and all your predictions. It can't be undone.", "Delete forever", true,
      field("Type your password to confirm", pwInput));
    if (!ok) return;
    try {
      await api("DELETE", "/api/me", { password: pwInput.value });
      state.user = null;
      toast("Your account has been deleted.");
      go("#/login");
    } catch (e) { toast(e.message, true); }
  });
  return h("div", {}, page("My profile", `Member since ${fmtDate(u.created_at)}`),
    h("div", { class: "grid grid-2" },
      h("div", { class: "card" }, h("h2", {}, "Personal details"), profile),
      h("div", { class: "card" }, h("h2", {}, "Password"), pw)),
    h("div", { class: "card danger-zone section-gap" }, h("h2", {}, "Delete account"),
      h("p", { class: "muted" }, "Removes your account and every prediction you saved."), del));
}

function localProfile(u) {
  const profile = h("form", { novalidate: true },
    field("Your name", h("input", { type: "text", name: "full_name", value: u.full_name, required: true, maxlength: 120 })),
    h("div", { class: "grid grid-2" },
      field("School", h("input", { type: "text", name: "school", value: u.school, maxlength: 120 })),
      field("Class", h("input", { type: "text", name: "class_name", value: u.class_name, maxlength: 60 }))),
    h("button", { class: "btn btn-primary", type: "submit" }, "Save changes"));
  onSubmit(profile, async (fd) => {
    state.user = await api("PATCH", "/api/me", Object.fromEntries([...fd.entries()].map(([k, v]) => [k, String(v).trim()])));
    renderNav(currentRoute().path);
    toast("Profile saved.");
  }, "Saving…");
  const wipe = h("button", { class: "btn btn-danger", type: "button" }, "Delete all my data");
  wipe.addEventListener("click", async () => {
    const ok = await confirmDialog("Delete all your data?", "Your profile and every saved prediction are removed from this phone. This can't be undone.", "Delete everything", true);
    if (!ok) return;
    await api("DELETE", "/api/me", {});
    toast("All data deleted.");
    state.user = await api("GET", "/api/auth/me");
    go("#/dashboard");
  });
  const server = h("button", { class: "btn btn-secondary", type: "button" }, "Connect to a school server");
  server.addEventListener("click", () => window.StudentPlatformNative.changeServer());
  return h("div", {}, page("My profile", "This app is running on your phone. Nothing is sent anywhere."),
    h("div", { class: "grid grid-2" },
      h("div", { class: "card" }, h("h2", {}, "Personal details"), profile),
      h("div", { class: "card" }, h("h2", {}, "Your data"),
        h("p", { class: "muted" }, `Saved privately on this phone: ${u.prediction_count} prediction${u.prediction_count === 1 ? "" : "s"}. Uninstalling the app removes it.`),
        h("div", { class: "actions" }, wipe),
        h("h2", { class: "section-gap" }, "School account"),
        h("p", { class: "muted" }, "If your school runs the Student Platform, you can connect to it to use your school account, notifications and teacher features."),
        h("div", { class: "actions" }, server))));
}

// ---------------------------------------------------------------------------------------------
// admin pages
// ---------------------------------------------------------------------------------------------
async function viewAdmin() {
  const [s, hl] = await Promise.all([api("GET", "/api/admin/stats"), api("GET", "/api/admin/health")]);
  const chart = h("div", { class: "chart-box" });
  const healthItems = [["Backend", hl.backend], ["Database", hl.database.startsWith("HEALTHY") ? "HEALTHY" : "ERROR"],
    ["Prediction model", hl.model.startsWith("HEALTHY") ? "HEALTHY" : "ERROR"],
    ["Email", hl.email_configured ? "HEALTHY" : "WARNING"]];
  const root = h("div", {}, page("Admin overview", "Platform activity and health at a glance.",
      h("a", { class: "btn btn-secondary", href: "#/admin/students" }, "Manage students"),
      h("a", { class: "btn btn-primary", href: "#/admin/system" }, "Run system doctor")),
    h("div", { class: "grid grid-4" },
      stat("Students", s.students_total, `${s.students_active} active · ${s.students_new_7d} new this week`),
      stat("Predictions", s.predictions_total, `${s.predictions_7d} this week`),
      stat("At-risk predictions", s.predictions_at_risk_share === null ? "–" : pct(s.predictions_at_risk_share), "share of all predictions"),
      stat("Signed-in sessions", s.active_sessions, `${s.admins} administrator${s.admins === 1 ? "" : "s"}`)),
    h("div", { class: "grid grid-2 section-gap" },
      h("div", { class: "card" }, h("h2", {}, "New students, last 30 days"), chart),
      h("div", { class: "card" }, h("h2", {}, "System health"),
        h("div", {}, healthItems.map(([n, st]) => h("div", { class: "check" }, statusBadge(st), h("span", { class: "name" }, n)))),
        h("dl", { class: "kv section-gap" },
          h("dt", {}, "Environment"), h("dd", {}, hl.environment),
          h("dt", {}, "Database"), h("dd", {}, hl.database_engine),
          h("dt", {}, "Uptime"), h("dd", {}, `${Math.floor(hl.metrics.uptime_seconds / 3600)} h ${Math.floor((hl.metrics.uptime_seconds % 3600) / 60)} min`),
          h("dt", {}, "Requests / errors"), h("dd", {}, `${hl.metrics.requests} / ${hl.metrics.server_errors}`),
          h("dt", {}, "Last doctor check"), h("dd", {}, hl.last_doctor_report
            ? h("span", {}, statusBadge(hl.last_doctor_report.overall), " ", fmtDate(hl.last_doctor_report.created_at)) : "Never")))));
  requestAnimationFrame(() => vbar(chart, s.signups_by_day.map((d) => ({ label: fmtDay(d.date + "T12:00:00Z"), value: d.count })),
    { label: "New students per day", showValues: false, everyNthLabel: 7 }));
  return root;
}

async function viewAdminStudents(params) {
  const pageNo = Math.max(1, Number(params.get("page")) || 1);
  const q = params.get("q") || "";
  const data = await api("GET", `/api/admin/users?page=${pageNo}&page_size=20&search=${encodeURIComponent(q)}`);
  const search = h("input", { type: "search", name: "q", value: q, placeholder: "Search name or email", "aria-label": "Search students" });
  const form = h("form", { class: "toolbar", role: "search" }, search, h("button", { class: "btn btn-secondary", type: "submit" }, "Search"));
  form.addEventListener("submit", (e) => { e.preventDefault(); go(`#/admin/students?q=${encodeURIComponent(search.value.trim())}`); });
  const rows = data.items.map((u) => {
    const toggle = h("button", { class: `btn btn-sm ${u.is_active ? "btn-secondary" : "btn-primary"}`, type: "button",
      disabled: u.id === state.user.id }, u.is_active ? "Deactivate" : "Activate");
    toggle.addEventListener("click", async () => {
      const act = !u.is_active;
      const ok = await confirmDialog(act ? "Activate account?" : "Deactivate account?",
        act ? `${u.full_name} will be able to log in again.` : `${u.full_name} will be signed out and can't log in until reactivated. Their data is kept.`,
        act ? "Activate" : "Deactivate", !act);
      if (!ok) return;
      try { await api("PATCH", `/api/admin/users/${u.id}`, { is_active: act }); toast(`Account ${act ? "activated" : "deactivated"}.`); render(); }
      catch (e) { toast(e.message, true); }
    });
    return h("tr", {}, h("td", {}, u.full_name), h("td", {}, u.email),
      h("td", {}, u.role === "admin" ? badge("info", "Admin") : "Student"),
      h("td", {}, [u.school, u.class_name].filter(Boolean).join(" · ") || h("span", { class: "muted" }, "—")),
      h("td", { class: "num" }, u.prediction_count),
      h("td", {}, u.last_login_at ? fmtDate(u.last_login_at) : h("span", { class: "muted" }, "Never")),
      h("td", {}, u.is_active ? badge("good", "Active") : badge("bad", "Deactivated")), h("td", {}, toggle));
  });
  return h("div", {}, page("Students", `${data.total} account${data.total === 1 ? "" : "s"}. Prediction details stay private to each student.`),
    form,
    data.items.length ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Name", "Email", "Role", "School / class", "Predictions", "Last login", "Status", ""].map((t, i) =>
        h("th", { scope: "col", class: i === 4 ? "num" : "" }, t)))), h("tbody", {}, rows)))
      : h("div", { class: "card empty" }, q ? `No accounts match “${q}”.` : "No accounts yet."),
    pager(data, pageNo, "#/admin/students", q ? `&q=${encodeURIComponent(q)}` : ""));
}

function doctorReportView(report) {
  const groups = {};
  for (const r of report.results) {
    if (!groups[r.category]) groups[r.category] = [];
    groups[r.category].push(r);
  }
  const s = report.summary;
  return h("div", { class: "stack" },
    h("div", { class: "actions" }, h("strong", {}, "Overall:"), statusBadge(report.overall),
      h("span", { class: "muted small" }, `${s.HEALTHY} healthy · ${s.FIXED} fixed · ${s.WARNING} warnings · ${s.ERROR} errors · ${fmtDate(report.created_at)}`)),
    ...(report.fixes_skipped || []).map((f) => h("div", { class: "callout callout-warn" },
      `Not applied automatically (needs confirmation on the server): ${f.fix}. Run health-check.bat on the server to approve it.`)),
    ...(report.fixes_failed || []).map((f) => h("div", { class: "callout callout-bad" }, `Repair failed: ${f.fix} — ${f.error}`)),
    ...Object.entries(groups).map(([cat, items]) => h("div", { class: "card" }, h("h3", {}, cat),
      items.map((r) => h("div", { class: "check" }, statusBadge(r.status), h("span", {}, h("span", { class: "name" }, r.name), ": ", r.message),
        ["WARNING", "ERROR"].includes(r.status) && r.explanation ? h("div", { class: "detail" }, `Why it matters: ${r.explanation}`) : null,
        ["WARNING", "ERROR"].includes(r.status) && r.solution ? h("div", { class: "detail" }, `How to fix: ${r.solution}`) : null)))));
}

async function viewAdminSystem() {
  const [hl, reports, backups] = await Promise.all([api("GET", "/api/admin/health"), api("GET", "/api/admin/doctor/reports?limit=10"),
    api("GET", "/api/admin/backups")]);
  const out = h("div", { class: "section-gap" });
  const runBtn = (label, fix) => {
    const b = h("button", { class: `btn ${fix ? "btn-primary" : "btn-secondary"}`, type: "button" }, label);
    b.addEventListener("click", async () => {
      setBusy(b, true, "Checking… (up to a minute)");
      try {
        const rep = await api("POST", `/api/admin/doctor/run?fix=${fix}`);
        out.replaceChildren(doctorReportView(rep));
        toast(`Doctor finished: ${rep.overall}`);
      } catch (e) { toast(e.message, true); }
      finally { setBusy(b, false); }
    });
    return b;
  };
  const reportList = reports.items.length ? h("div", { class: "table-wrap" }, h("table", {},
    h("thead", {}, h("tr", {}, ["When", "Source", "Result", "Summary", ""].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, reports.items.map((r) => {
      const view = h("button", { class: "btn btn-ghost btn-sm", type: "button" }, "View");
      view.addEventListener("click", async () => {
        try { out.replaceChildren(doctorReportView(await api("GET", `/api/admin/doctor/reports/${r.id}`))); out.scrollIntoView({ behavior: "smooth" }); }
        catch (e) { toast(e.message, true); }
      });
      return h("tr", {}, h("td", {}, fmtDate(r.created_at)), h("td", {}, r.source), h("td", {}, statusBadge(r.overall)),
        h("td", {}, `${r.summary.HEALTHY} ok, ${r.summary.FIXED} fixed, ${r.summary.WARNING} warn, ${r.summary.ERROR} err`), h("td", {}, view));
    })))) : h("p", { class: "muted" }, "No reports yet. Run the doctor above.");

  const backupBtn = h("button", { class: "btn btn-secondary", type: "button" }, "Create backup now");
  backupBtn.addEventListener("click", async () => {
    setBusy(backupBtn, true, "Backing up…");
    try { const b = await api("POST", "/api/admin/backups"); toast(`Backup created: ${b.name}`); render(); }
    catch (e) { toast(e.message, true); setBusy(backupBtn, false); }
  });

  const m = hl.metrics;
  return h("div", {}, page("System", "Health, the Student System Doctor, logs and backups.",
      h("a", { class: "btn btn-secondary", href: "#/admin/logs" }, "View logs"),
      h("a", { class: "btn btn-secondary", href: "#/admin/settings" }, "Settings")),
    h("div", { class: "grid grid-4" },
      stat("Backend", hl.backend, `Python ${hl.python}`),
      stat("Database", hl.database.startsWith("HEALTHY") ? "HEALTHY" : "ERROR", hl.database_engine),
      stat("Response time", m.latency_ms_p50 === null ? "–" : `${m.latency_ms_p50} ms`, m.latency_ms_p95 === null ? "" : `95% under ${m.latency_ms_p95} ms`),
      stat("Server errors", m.server_errors, `${m.requests} requests since start`)),
    h("div", { class: "card section-gap" }, h("h2", {}, "Student System Doctor"),
      h("p", { class: "muted" }, "Runs real tests of every part of the platform. “Check and repair” also fixes safe problems automatically and re-tests; risky repairs are never applied from here."),
      h("div", { class: "actions" }, runBtn("Run check", false), runBtn("Check and repair", true)), out),
    h("div", { class: "card section-gap" }, h("h2", {}, "Previous reports"), reportList),
    h("div", { class: "card section-gap" }, h("h2", {}, "Database backups"),
      h("p", { class: "muted small" }, hl.database_engine === "SQLite"
        ? "Backups are stored on the server in the backups folder (newest 14 kept)."
        : "PostgreSQL: your hosting provider keeps automatic daily backups. Manual backups need pg_dump on the server."),
      h("div", { class: "actions" }, backupBtn),
      backups.items.length ? h("ul", {}, backups.items.map((b) =>
        h("li", {}, h("a", { href: `/api/admin/backups/${encodeURIComponent(b.name)}`, download: b.name }, b.name),
          h("span", { class: "muted small" }, ` (${(b.size_bytes / 1024).toFixed(0)} KB)`)))) : h("p", { class: "muted" }, "No backups yet.")));
}

async function viewAdminLogs(params) {
  const tab = params.get("tab") || "errors";
  const level = params.get("level") || "WARNING";
  const tabs = h("div", { class: "tabs", role: "tablist" },
    [["errors", "Error log"], ["audit", "Security events"]].map(([id, text]) =>
      h("a", { class: "btn btn-secondary btn-sm", role: "tab", "aria-selected": String(tab === id), href: `#/admin/logs?tab=${id}` }, text)));
  let body;
  if (tab === "audit") {
    const data = await api("GET", "/api/admin/audit?limit=200");
    body = data.items.length ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["When", "Event", "User id", "Detail", "IP"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, data.items.map((e) => h("tr", {}, h("td", {}, fmtDate(e.created_at)), h("td", {}, e.event),
        h("td", {}, e.actor_id ?? "—"), h("td", {}, e.detail || "—"), h("td", {}, e.ip || "—"))))))
      : h("p", { class: "muted" }, "No events yet.");
  } else {
    const data = await api("GET", `/api/admin/logs?level=${level}&limit=200`);
    const sel = h("select", { "aria-label": "Minimum level" }, ["INFO", "WARNING", "ERROR"].map((l) => h("option", { value: l, selected: l === level }, l)));
    sel.addEventListener("change", () => go(`#/admin/logs?tab=errors&level=${sel.value}`));
    body = h("div", {}, h("div", { class: "toolbar" }, h("label", { for: "lvl" }, "Show level and above:"), Object.assign(sel, { id: "lvl" })),
      data.items.length ? h("div", { class: "card" }, data.items.map((e) => h("div", { class: "log-entry" },
        h("div", { class: "actions" }, badge(e.level === "INFO" ? "neutral" : ["ERROR", "CRITICAL"].includes(e.level) ? "bad" : "warn", e.level),
          h("span", { class: "muted small" }, `${e.time} · ${e.logger}`)),
        h("div", { class: "log" }, e.message))))
        : h("div", { class: "card empty" }, `No ${level.toLowerCase()} entries. That's good news.`));
  }
  return h("div", {}, page("Logs", "Server errors and security-relevant events."), tabs, body);
}

async function viewAdminSettings() {
  const s = await api("GET", "/api/admin/settings");
  const form = h("form", { novalidate: true },
    h("label", { class: "checkbox" }, h("input", { type: "checkbox", name: "registration_open", checked: s.registration_open }),
      "Allow new students to register"),
    h("label", { class: "checkbox" }, h("input", { type: "checkbox", name: "allow_account_deletion", checked: s.allow_account_deletion }),
      "Allow students to delete their own account"),
    field("Announcement banner", h("input", { type: "text", name: "announcement", value: s.announcement, maxlength: 300 }),
      { hint: "Shown at the top of every page. Leave empty to hide." }),
    h("button", { class: "btn btn-primary", type: "submit" }, "Save settings"));
  onSubmit(form, async (fd) => {
    await api("PUT", "/api/admin/settings", { registration_open: fd.has("registration_open"),
      allow_account_deletion: fd.has("allow_account_deletion"), announcement: String(fd.get("announcement") || "").trim() });
    state.config = await api("GET", "/api/public-config");
    renderBanner();
    toast("Settings saved.");
  }, "Saving…");

  const fileInput = h("input", { type: "file", name: "file", accept: ".csv,text/csv", required: true });
  const result = h("div", {});
  const batch = h("form", { novalidate: true },
    field("Class CSV file", fileInput, { hint: "Columns: study_hours_per_week, attendance_pct, previous_score, sleep_hours, assignments_completed_pct, tutoring_sessions_per_month, parental_education, motivation_level, internet_access, extracurricular. Extra columns (e.g. student_id) are kept. Max 5 MB." }),
    h("button", { class: "btn btn-primary", type: "submit" }, "Score file"), result);
  onSubmit(batch, async (fd) => {
    if (!fileInput.files.length) throw new Error("Choose a CSV file first.");
    const res = await api("POST", "/api/admin/batch-predict", fd, { raw: true, form: true });
    const blob = await res.blob();
    const save = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Save predictions.csv");
    save.addEventListener("click", async () => { await pwa.saveBlob(blob, "predictions.csv"); toast("Saved predictions.csv"); });
    result.replaceChildren(h("div", { class: "form-ok section-gap", role: "status" },
      `Scored ${res.headers.get("X-Rows")} students · average predicted score ${res.headers.get("X-Average-Score")} · ${res.headers.get("X-Flagged-At-Risk")} flagged at risk. `,
      save));
  }, "Scoring…");
  return h("div", {}, page("Settings", "Platform-wide options."),
    h("div", { class: "grid grid-2" },
      h("div", { class: "card" }, h("h2", {}, "Platform"), form),
      h("div", { class: "card" }, h("h2", {}, "Batch prediction"), h("p", { class: "muted small" }, "Score a whole class at once. Results are not stored."), batch)));
}

// ---------------------------------------------------------------------------------------------
// download page (public), notifications, admin app management
// ---------------------------------------------------------------------------------------------
const ICONS = {
  android: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M17.6 9.48l1.84-3.18a.38.38 0 0 0-.66-.38l-1.86 3.22A11.4 11.4 0 0 0 12 8.13a11.4 11.4 0 0 0-4.92 1.01L5.22 5.92a.38.38 0 0 0-.66.38L6.4 9.48A10.8 10.8 0 0 0 1 18h22a10.8 10.8 0 0 0-5.4-8.52ZM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5Zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5Z"/></svg>',
  windows: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M3 5.1 10.4 4v7.1H3V5.1Zm0 13.8L10.4 20v-7.1H3v6Zm8.4 1.2L21 21.5v-8.6h-9.6v7.2ZM11.4 3.9 21 2.5v8.6h-9.6V3.9Z"/></svg>',
  macos: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M16.4 12.6c0-2.6 2.1-3.8 2.2-3.9a4.8 4.8 0 0 0-3.8-2c-1.6-.2-3.1.9-3.9.9-.8 0-2-.9-3.4-.9a5 5 0 0 0-4.2 2.6c-1.8 3.1-.5 7.7 1.3 10.2.9 1.2 1.9 2.6 3.2 2.6 1.3-.1 1.8-.8 3.3-.8s2 .8 3.4.8 2.2-1.3 3.1-2.5a10 10 0 0 0 1.4-2.9 4.4 4.4 0 0 1-2.6-4.1ZM13.9 5.1A4.4 4.4 0 0 0 15 1.9a4.5 4.5 0 0 0-2.9 1.5 4.2 4.2 0 0 0-1 3.1 3.7 3.7 0 0 0 2.8-1.4Z"/></svg>',
  pwa: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M17 1H7a2 2 0 0 0-2 2v18a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V3a2 2 0 0 0-2-2Zm0 18H7V5h10v14Zm-5-2 4-4h-3V7h-2v6H8l4 4Z"/></svg>',
  browser: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm6.9 6h-2.9a15.7 15.7 0 0 0-1.4-3.6A8 8 0 0 1 18.9 8ZM12 4c.8 1.2 1.5 2.5 1.9 4h-3.8c.4-1.4 1.1-2.8 1.9-4ZM4.3 14a8.2 8.2 0 0 1 0-4h3.4a16.5 16.5 0 0 0 0 4H4.3Zm.8 2h3a15.7 15.7 0 0 0 1.3 3.6A8 8 0 0 1 5.1 16ZM8 8H5.1a8 8 0 0 1 4.3-3.6C8.8 5.5 8.4 6.7 8 8Zm4 12c-.8-1.2-1.5-2.5-1.9-4h3.8c-.4 1.4-1.1 2.8-1.9 4Zm2.3-6H9.7a14.6 14.6 0 0 1 0-4h4.6a14.6 14.6 0 0 1 0 4Zm.3 5.6c.6-1.1 1.1-2.3 1.4-3.6h2.9a8 8 0 0 1-4.3 3.6ZM16.3 14a16.5 16.5 0 0 0 0-4h3.4a8.2 8.2 0 0 1 0 4h-3.4Z"/></svg>',
};
const iconEl = (name) => { const s = h("span", { class: "pi", "aria-hidden": "true" }); s.innerHTML = ICONS[name]; return s; };  // fixed markup
const fmtSize = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : b ? `${Math.max(1, Math.round(b / 1024))} KB` : "size not given");

function releaseMeta(r) {
  return h("div", { class: "meta" }, h("span", {}, `Version ${r.version}`), h("span", {}, fmtSize(r.size_bytes)),
    r.published_at ? h("span", {}, `Released ${new Date(r.published_at).toLocaleDateString()}`) : null);
}

function checksum(r) {
  return r.sha256 ? h("details", {}, h("summary", { class: "small muted" }, "Check the file (SHA-256)"),
    h("p", { class: "hash" }, r.sha256)) : null;
}

const STEPS = {
  android: ["Tap the download button and open the file when it finishes.",
    "If Android asks, allow your browser to “Install unknown apps” (Settings opens for you), then go back.",
    "Tap Install, then Open.", "Log in with your Student Platform account (or create one)."],
  windows: ["Click the download button and run the downloaded file.",
    "If Windows SmartScreen shows “Windows protected your PC”, click More info → Run anyway.",
    "The app installs in a few seconds and adds a desktop shortcut. No administrator rights needed.",
    "Log in with your Student Platform account (or create one)."],
  macos: ["Download and open the file.", "Drag Student Platform into Applications.",
    "The first time, right-click the app and choose Open.", "Log in with your Student Platform account."],
};
const REQUIREMENTS = { android: "Android 8.0 or newer", windows: "Windows 10 or 11, 64-bit", macos: "macOS 12 or newer" };

function nativeCard(platform, release, primary) {
  const btn = h("a", { class: "btn btn-download", href: release.download_url, download: "" },
    `Download for ${{ android: "Android", windows: "Windows", macos: "Mac" }[platform]} (${fmtSize(release.size_bytes)})`);
  return h("section", { class: `card dl-card${primary ? " dl-primary" : ""}`, "aria-label": `${platform} app` },
    primary ? h("span", { class: "tag" }, `Recommended for your ${pwa.detectDevice().label}`) : null,
    h("div", { class: "head" }, iconEl(platform), h("div", {}, h("h2", {},
      { android: "Android app", windows: "Windows app", macos: "Mac app" }[platform]), releaseMeta(release))),
    release.notes ? h("p", { class: "small" }, release.notes) : null,
    h("ol", {}, STEPS[platform].map((t) => h("li", {}, t))),
    h("p", { class: "small muted" }, `Requires ${release.min_os || REQUIREMENTS[platform]}.`),
    h("div", { class: "actions" }, btn), checksum(release));
}

function pwaCard(primary) {
  const dev = pwa.detectDevice();
  const box = h("div", { class: "actions" });
  const steps = h("ol", {});
  const setSteps = (items) => steps.replaceChildren(...items.map((t) => h("li", {}, t)));
  if (pwa.isStandalone()) {
    box.append(badge("good", "Installed - you're using the app now"));
  } else if (pwa.canPromptInstall()) {
    const b = h("button", { class: "btn btn-primary", type: "button" }, "Install app");
    b.addEventListener("click", async () => {
      const outcome = await pwa.promptInstall();
      if (outcome === "accepted") toast("Installing… Look for Student Platform on your home screen or desktop.");
      render();
    });
    box.append(b);
    setSteps(["Click Install app and confirm.", "Open Student Platform from your home screen, Start menu or Dock.",
      "Log in with your account."]);
  }
  if (!pwa.isStandalone() && !pwa.canPromptInstall()) {
    if (dev.os === "iphone" || dev.os === "ipad") {
      setSteps(dev.browser === "Safari" ? ["Tap the Share button (square with an arrow) in Safari.",
        "Scroll down and tap “Add to Home Screen”, then Add.", "Open Student Platform from your home screen and log in."]
        : ["Open this page in Safari (installing works from Safari on iPhone and iPad).", "Tap Share → “Add to Home Screen”.",
          "Open Student Platform from your home screen and log in."]);
    } else if (dev.os === "android") {
      setSteps([`Open the menu (⋮) in ${dev.browser}.`, "Tap “Install app” or “Add to Home screen”.", "Open it from your home screen and log in."]);
    } else if (dev.browser === "Firefox") {
      setSteps(["Firefox on computers can't install web apps. Open this page in Chrome or Edge to install it,",
        "or simply bookmark this page and keep using it in Firefox."]);
    } else if (dev.browser === "Safari" && dev.os === "macos") {
      setSteps(["In Safari, choose File → Add to Dock (macOS Sonoma or newer).", "Open Student Platform from the Dock and log in."]);
    } else {
      setSteps([`In ${dev.browser}, open the menu and choose “Install Student Platform” (or the install icon in the address bar).`,
        "Open it from your Start menu, desktop or app launcher and log in."]);
    }
  }
  return h("section", { class: `card dl-card${primary ? " dl-primary" : ""}`, "aria-label": "Install web app" },
    primary ? h("span", { class: "tag" }, `Recommended for your ${dev.label}`) : null,
    h("div", { class: "head" }, iconEl("pwa"), h("div", {}, h("h2", {}, "Install from your browser"),
      h("div", { class: "meta" }, h("span", {}, "No app store needed"), h("span", {}, "Always up to date")))),
    h("p", { class: "small" }, "Adds Student Platform to your home screen or desktop and opens it in its own window, like any other app."),
    steps, h("p", { class: "small muted" }, "Works in Chrome, Edge and Samsung Internet; Safari on iPhone, iPad and Mac."), box);
}

function browserCard() {
  const addr = location.origin;
  const copy = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Copy address");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(addr); toast("Address copied."); } catch { toast("Select the address and copy it.", true); }
  });
  return h("section", { class: "card dl-card", "aria-label": "Use in a browser" },
    h("div", { class: "head" }, iconEl("browser"), h("div", {}, h("h2", {}, "Use it in any browser"),
      h("div", { class: "meta" }, h("span", {}, "Nothing to install")))),
    h("p", { class: "small" }, "Open the platform on any phone, tablet or computer and log in. Your account and data are the same everywhere."),
    h("div", { class: "copy-row" }, h("code", {}, addr), copy));
}

const shots = (cls) => h("div", { class: cls },
  h("img", { class: "phone", src: "/static/img/screen-mobile.jpg", alt: "Student dashboard on a phone", width: 540, height: 919, loading: "lazy" }),
  h("img", { class: "desk", src: "/static/img/screen-desktop.jpg", alt: "Student dashboard on a computer", width: 1280, height: 860, loading: "lazy" }));

async function viewDownload() {
  const info = await api("GET", "/api/apps");
  const dev = pwa.detectDevice();
  const native = pwa.nativeApp();
  const P = info.platforms;
  // Only installers that run on this device are offered directly; the rest sit in a collapsed
  // "another device" section (e.g. a teacher on a laptop fetching the Android app for a phone).
  const nativeFor = { android: "android", windows: "windows", macos: "macos" }[dev.os];
  const options = [];  // [key, element]
  if (nativeFor && P[nativeFor].available) options.push([nativeFor, nativeCard(nativeFor, P[nativeFor].latest, true)]);
  else if (info.pwa_enabled) options.push(["pwa", pwaCard(true)]);
  if (info.pwa_enabled && !options.some(([k]) => k === "pwa")) options.push(["pwa", pwaCard(false)]);
  options.push(["browser", browserCard()]);
  const [primary, ...others] = options;
  const elsewhere = ["android", "windows", "macos"].filter((k) => k !== nativeFor && P[k].available)
    .map((k) => nativeCard(k, P[k].latest, false));

  const support = info.support_email
    ? h("p", {}, "Need help? Email ", h("code", {}, info.support_email), " (or ask your teacher).")
    : h("p", {}, "Need help? Ask your teacher or your school's Student Platform administrator.");
  const reqRows = [
    ...["android", "windows", "macos"].filter((k) => P[k].available).map((k) => [P[k].label + " app", P[k].latest.min_os || REQUIREMENTS[k]]),
    ...(info.pwa_enabled ? [["Browser install", "Chrome, Edge or Samsung Internet; Safari on iPhone/iPad (iOS 16.4+) and Mac (macOS 14+)"]] : []),
    ["Browser", "Any up-to-date browser"], ["Internet", "Needed to log in and save predictions"]];

  const faq = [
    ["Do I need a new account for the app?", "No. The apps and the website use the same account, so your predictions and history appear everywhere."],
    ["Is the download safe?", "Only download the app from this page. Each file's SHA-256 fingerprint is shown under its button, so your school can check it hasn't been changed."],
    ["Android says the app is blocked or from an unknown source", "Apps installed outside Google Play need your permission once: allow “Install unknown apps” for your browser when Android asks."],
    ["Windows shows “Windows protected your PC”", "SmartScreen warns about new apps that aren't widely downloaded yet. Click More info → Run anyway if you downloaded it from this page."],
    ["How do updates work?", "The apps check for a new version when they start and ask before installing. The browser version always shows the latest site and offers “Update now” when it changes."],
    ["Does it work offline?", "It needs internet to log in and save predictions. Without a connection it shows an offline page; no private data is stored on your device for offline use."],
    ["How do I uninstall it?", "Android: press and hold the icon → Uninstall. Windows: Settings → Apps → Student Platform → Uninstall. Browser app: open it, then use the menu → Uninstall."],
  ];

  if (pwa.canPromptInstall() === false) {
    const off = pwa.onInstallChange(() => { off(); if (currentRoute().path === "/download") render(); });
  }

  return h("div", {},
    h("div", { class: "dl-hero" },
      h("div", { class: "stack" },
        h("h1", { tabindex: "-1" }, native ? "You're using the Student Platform app" : "Get the Student Platform app"),
        h("p", { class: "muted" }, "Predict your score, track your progress and get updates on your phone, tablet or computer. One account works everywhere."),
        h("p", { class: "small" }, `Detected: ${dev.label} · ${dev.browser}`,
          native ? ` · app version ${native.version}` : "")),
      shots("dl-shots dl-shots-wide")),
    primary[1],
    shots("dl-shots dl-shots-narrow section-gap"),  // on phones the previews come after the install option
    others.length ? h("h2", { class: "section-gap" }, "Other ways to get it") : null,
    others.length ? h("div", { class: "dl-options section-gap" }, others.map(([, el]) => el)) : null,
    elsewhere.length ? h("details", { class: "other-devices" }, h("summary", {}, "Get the app for another device"),
      h("div", { class: "dl-options section-gap" }, elsewhere)) : null,
    h("div", { class: "grid grid-2 section-gap" },
      h("section", { class: "card" }, h("h2", {}, "System requirements"),
        h("div", { class: "table-wrap section-gap" }, h("table", {}, h("tbody", {},
          reqRows.map(([a, b]) => h("tr", {}, h("th", { scope: "row" }, a), h("td", {}, b))))))),
      h("section", { class: "card" }, h("h2", {}, "Questions"), faq.map(([q, a]) => h("details", { class: "faq" }, h("summary", {}, q), h("p", {}, a))),
        h("div", { class: "section-gap" }, h("h3", {}, "Support"), support))));
}

async function viewNotifications() {
  const data = await api("GET", "/api/notifications");
  api("POST", "/api/notifications/read-all").then(() => { state.unread = 0; updateBell(); }).catch(() => {});
  const perm = pwa.notificationPermission();
  let permBox;
  if (perm === "granted") permBox = h("p", { class: "small" }, badge("good", "Notifications are on for this device"));
  else if (perm === "denied") permBox = h("p", { class: "small muted" }, "Notifications are blocked for this site. Turn them on in your browser or phone settings.");
  else if (perm === "unsupported") permBox = h("p", { class: "small muted" }, "This browser can't show notifications. New messages still appear here.");
  else {
    const b = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Turn on notifications");
    b.addEventListener("click", async () => { await pwa.requestNotificationPermission(); setTimeout(render, 800); });
    permBox = h("div", { class: "actions" }, b, h("span", { class: "small muted" }, "Get a message when there's a new app version or an announcement."));
  }
  return h("div", {}, page("Notifications", "Announcements and app updates."), h("div", { class: "card" }, permBox),
    h("div", { class: "card section-gap" }, data.items.length ? data.items.map((n) => h("div", { class: `notice${n.unread ? " unread" : ""}` },
      h("span", { class: "title" }, n.title), n.body ? h("span", { class: "small" }, n.body) : null,
      h("span", { class: "small muted" }, fmtDate(n.created_at), n.link ? " · " : "", n.link ? h("a", { href: n.link }, "Open") : null)))
      : h("p", { class: "empty" }, "No notifications yet.")));
}

function uploadWithProgress(fd, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/admin/apps/releases");
    xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
    xhr.upload.addEventListener("progress", (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); });
    xhr.addEventListener("load", () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error((data && data.detail) || `Upload failed (${xhr.status}).`));
    });
    xhr.addEventListener("error", () => reject(new Error("Upload interrupted. Check the connection and try again.")));
    xhr.send(fd);
  });
}

async function viewAdminApps() {
  const [rel, stats, settings] = await Promise.all([api("GET", "/api/admin/apps/releases"), api("GET", "/api/admin/apps/stats"),
    api("GET", "/api/admin/settings")]);
  const chart = h("div", { class: "chart-box" });
  const statusBadgeRel = (s) => badge({ published: "good", draft: "neutral", withdrawn: "warn" }[s], s[0].toUpperCase() + s.slice(1));

  // availability
  const avail = h("form", { novalidate: true },
    ...[["apps_android_enabled", "Offer the Android app"], ["apps_windows_enabled", "Offer the Windows app"],
      ["apps_macos_enabled", "Offer the Mac app"], ["apps_pwa_enabled", "Offer “Install from your browser”"]].map(([k, t]) =>
      h("label", { class: "checkbox" }, h("input", { type: "checkbox", name: k, checked: settings[k] }), t)),
    field("Support email shown on the download page", h("input", { type: "email", name: "support_email", value: settings.support_email || "" }),
      { hint: "Optional. Leave empty to tell students to ask their teacher." }),
    h("button", { class: "btn btn-primary", type: "submit" }, "Save availability"));
  onSubmit(avail, async (fd) => {
    await api("PUT", "/api/admin/settings", {
      apps_android_enabled: fd.has("apps_android_enabled"), apps_windows_enabled: fd.has("apps_windows_enabled"),
      apps_macos_enabled: fd.has("apps_macos_enabled"), apps_pwa_enabled: fd.has("apps_pwa_enabled"),
      support_email: String(fd.get("support_email") || "").trim() });
    toast("Download page updated.");
  }, "Saving…");

  // new release
  const fileInput = h("input", { type: "file", name: "file", accept: ".apk" });
  const platformSel = h("select", { name: "platform" }, [["android", "Android (.apk)"], ["windows", "Windows (.exe installer)"],
    ["macos", "Mac (.dmg or zipped .app)"]].map(([v, t]) => h("option", { value: v }, t)));
  platformSel.addEventListener("change", () => { fileInput.accept = { android: ".apk", windows: ".exe", macos: ".dmg,.zip" }[platformSel.value]; });
  const srcFile = h("input", { type: "radio", name: "source", value: "file", checked: true });
  const srcUrl = h("input", { type: "radio", name: "source", value: "url" });
  const fileBox = field("Installer file", fileInput, { hint: `Checked automatically: it must really be an app for the chosen platform. Max ${rel.max_upload_mb} MB.` });
  const urlBox = h("div", { hidden: true },
    field("Download link (https://)", h("input", { type: "text", name: "external_url", placeholder: "https://github.com/…/releases/download/…" }),
      { hint: "For files hosted elsewhere, e.g. GitHub Releases. Students are sent to this link." }),
    h("div", { class: "grid grid-2" }, field("File size in bytes (optional)", h("input", { type: "number", name: "size_bytes", min: 0 })),
      field("SHA-256 (optional)", h("input", { type: "text", name: "sha256", maxlength: 64 }))));
  const toggleSrc = () => { fileBox.hidden = srcUrl.checked; urlBox.hidden = !srcUrl.checked; };
  srcFile.addEventListener("change", toggleSrc);
  srcUrl.addEventListener("change", toggleSrc);
  const progress = h("progress", { max: 1, value: 0, hidden: true, class: "upload-progress" });
  const relForm = h("form", { novalidate: true },
    h("div", { class: "grid grid-2" }, field("Platform", platformSel),
      field("Version", h("input", { type: "text", name: "version", placeholder: "1.0.0", required: true }), { hint: "Three numbers, higher than the last one." })),
    h("fieldset", {}, h("legend", {}, "Installer"), h("div", { class: "seg" },
      h("label", {}, srcFile, "Upload a file"), h("label", {}, srcUrl, "Link to a file"))),
    fileBox, urlBox,
    field("What's new", h("textarea", { name: "notes", rows: 3, maxlength: 2000 }), { hint: "Shown on the download page and in the update notification." }),
    field("Minimum system (optional)", h("input", { type: "text", name: "min_os", maxlength: 60, placeholder: "e.g. Android 8.0 or newer" })),
    progress, h("button", { class: "btn btn-primary", type: "submit" }, "Add release as draft"));
  onSubmit(relForm, async (fd) => {
    const source = fd.get("source");
    fd.delete("source");
    if (source === "url") fd.delete("file");
    else {
      if (!fileInput.files.length) throw new Error("Choose the installer file.");
      fd.delete("external_url"); fd.delete("size_bytes"); fd.delete("sha256");
    }
    if (!fd.get("size_bytes")) fd.delete("size_bytes");
    progress.hidden = false;
    try { await uploadWithProgress(fd, (v) => { progress.value = v; }); } finally { progress.hidden = true; }
    toast("Release added as a draft. Publish it to offer it to students.");
    render();
  }, "Uploading…");

  // releases table
  const rows = rel.items.map((r) => {
    const acts = h("div", { class: "actions" });
    const act = (label, cls, fn) => { const b = h("button", { class: `btn btn-sm ${cls}`, type: "button" }, label); b.addEventListener("click", fn); return b; };
    if (r.status !== "published") {
      acts.append(act("Publish", "btn-primary", async () => {
        const notify = h("input", { type: "checkbox", checked: true, id: "notify-students" });
        const ok = await confirmDialog(`Publish ${r.platform} ${r.version}?`,
          "Students will see it on the download page, and installed apps will offer the update.", "Publish", false,
          h("label", { class: "checkbox" }, notify, "Notify all students"));
        if (!ok) return;
        try { await api("POST", `/api/admin/apps/releases/${r.id}/publish?notify=${notify.checked}`); toast("Published."); render(); }
        catch (e) { toast(e.message, true); }
      }));
    }
    if (r.status === "published") {
      acts.append(act("Withdraw", "btn-secondary", async () => {
        if (!(await confirmDialog("Withdraw this release?", "It disappears from the download page and update checks. Installed apps keep working.", "Withdraw", true))) return;
        try { await api("POST", `/api/admin/apps/releases/${r.id}/withdraw`); toast("Withdrawn."); render(); } catch (e) { toast(e.message, true); }
      }));
    } else {
      acts.append(act("Delete", "btn-ghost", async () => {
        if (!(await confirmDialog("Delete this release?", "The record and its uploaded file are removed for good.", "Delete", true))) return;
        try { await api("DELETE", `/api/admin/apps/releases/${r.id}`); toast("Deleted."); render(); } catch (e) { toast(e.message, true); }
      }));
    }
    return h("tr", {}, h("td", {}, iconEl(r.platform), " ", r.platform), h("td", {}, r.version), h("td", {}, statusBadgeRel(r.status)),
      h("td", { class: "num" }, fmtSize(r.size_bytes)), h("td", { class: "num" }, r.download_count),
      h("td", {}, r.storage === "url" ? "Link" : "Uploaded"), h("td", {}, r.published_at ? fmtDate(r.published_at) : "—"), h("td", {}, acts));
  });

  // announcement
  const notifyForm = h("form", { novalidate: true },
    field("Title", h("input", { type: "text", name: "title", maxlength: 120, required: true })),
    field("Message", h("textarea", { name: "body", rows: 2, maxlength: 500 })),
    h("button", { class: "btn btn-primary", type: "submit" }, "Send to all students"));
  onSubmit(notifyForm, async (fd) => {
    await api("POST", "/api/admin/notifications", { title: String(fd.get("title") || "").trim(), body: String(fd.get("body") || "").trim() });
    notifyForm.reset();
    toast("Notification sent.");
  }, "Sending…");

  const root = h("div", {}, page("App management", "Releases for the Android, Windows and Mac apps, availability and downloads.",
      h("a", { class: "btn btn-secondary", href: "#/download" }, "View download page")),
    h("div", { class: "grid grid-4" }, stat("Downloads", stats.total, "all platforms"), stat("Android", stats.by_platform.android),
      stat("Windows", stats.by_platform.windows), stat("Mac", stats.by_platform.macos)),
    h("div", { class: "card section-gap" }, h("h2", {}, "Releases"),
      rel.items.length ? h("div", { class: "table-wrap section-gap" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Platform", "Version", "Status", "Size", "Downloads", "File", "Published", ""].map((t, i) =>
          h("th", { scope: "col", class: [3, 4].includes(i) ? "num" : "" }, t)))), h("tbody", {}, rows)))
        : h("p", { class: "muted" }, "No releases yet. Add the first one below.")),
    h("div", { class: "grid grid-2 section-gap" },
      h("section", { class: "card" }, h("h2", {}, "Add a release"), relForm),
      h("div", { class: "stack" },
        h("section", { class: "card" }, h("h2", {}, "Availability"), avail),
        h("section", { class: "card" }, h("h2", {}, "Notify students"), notifyForm))),
    h("section", { class: "card section-gap" }, h("h2", {}, "Downloads, last 30 days"), chart));
  requestAnimationFrame(() => vbar(chart, stats.by_day.map((d) => ({ label: fmtDay(d.date + "T12:00:00Z"), value: d.count })),
    { label: "Downloads per day", showValues: false, everyNthLabel: 7 }));
  return root;
}

// ---------------------------------------------------------------------------------------------
// router
// ---------------------------------------------------------------------------------------------
const ROUTES = {
  "/login": { view: viewLogin, guest: true, title: "Log in" },
  "/register": { view: viewRegister, guest: true, title: "Create account" },
  "/forgot": { view: viewForgot, guest: true, title: "Forgot password" },
  "/reset": { view: viewReset, public: true, title: "Reset password" },
  "/dashboard": { view: viewDashboard, auth: true, title: "Dashboard" },
  "/predict": { view: viewPredict, auth: true, title: "New prediction" },
  "/history": { view: viewHistory, auth: true, title: "My history" },
  "/insights": { view: viewInsights, auth: true, title: "How it works" },
  "/profile": { view: viewProfile, auth: true, title: "Profile" },
  "/admin": { view: viewAdmin, admin: true, title: "Admin" },
  "/admin/students": { view: viewAdminStudents, admin: true, title: "Students" },
  "/admin/system": { view: viewAdminSystem, admin: true, title: "System" },
  "/admin/logs": { view: viewAdminLogs, admin: true, title: "Logs" },
  "/admin/settings": { view: viewAdminSettings, admin: true, title: "Settings" },
  "/admin/apps": { view: viewAdminApps, admin: true, title: "App management" },
  "/download": { view: viewDownload, public: true, title: "Download the app" },
  "/notifications": { view: viewNotifications, auth: true, title: "Notifications" },
  "/ai": { view: viewAIBrain, auth: true, title: "AI Brain" },
};

// AI Brain add-on: its code lives in ai.js and is only loaded when the page is opened.
async function viewAIBrain() {
  const { viewAI } = await import("./ai.js");
  return viewAI({ h, api, toast, page, setBusy, state, isLocal: Boolean(localApi()) });
}

function currentRoute() {
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, query = ""] = raw.split("?");
  return { path, params: new URLSearchParams(query) };
}

let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  const { path, params } = currentRoute();
  const home = state.user ? (state.user.role === "admin" ? "#/admin" : "#/dashboard") : "#/login";
  const route = ROUTES[path];
  if (!route) {
    if (path === "/" || path === "") { go(home); return; }
    renderNav(path);
    app.replaceChildren(h("div", { class: "card empty" }, h("h1", { tabindex: "-1" }, "Page not found"),
      h("a", { class: "btn btn-primary", href: home }, "Go to the start page")));
    return;
  }
  if ((route.auth || route.admin) && !state.user) { go("#/login"); return; }
  if (route.admin && state.user.role !== "admin") { go("#/dashboard"); return; }
  if (route.guest && state.user) { go(home); return; }
  if (state.user) startPolling();
  renderNav(path);
  document.title = `${route.title} · Student Platform`;
  app.replaceChildren(h("p", { class: "loading", role: "status" }, "Loading…"));
  try {
    const view = await route.view(params);
    if (seq !== renderSeq) return;  // user navigated away meanwhile
    app.replaceChildren(view);
  } catch (err) {
    if (seq !== renderSeq) return;
    app.replaceChildren(h("div", { class: "card" }, h("h1", { tabindex: "-1" }, "Couldn't load this page"),
      h("p", { class: "form-error", role: "alert" }, err.message),
      h("button", { class: "btn btn-primary", type: "button", onclick: () => render() }, "Try again")));
  }
  const heading = app.querySelector("h1");
  (heading || document.getElementById("main")).focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

async function boot() {
  try { state.config = await api("GET", "/api/public-config"); } catch { state.config = null; }
  renderBanner();
  try { state.user = await api("GET", "/api/auth/me"); } catch { state.user = null; }
  window.addEventListener("hashchange", render);
  render();
  pwa.watchConnection();
  pwa.registerServiceWorker();
}

boot();
