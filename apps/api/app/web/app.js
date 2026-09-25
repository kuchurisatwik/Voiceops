/* VoiceOps operator console -- dependency-free SPA (Stitch design, real API).
 *
 * Same-origin (no CORS), no build step. Hash-routed. The bearer token lives in
 * localStorage; every request is tenant-scoped server-side from that token.
 */
(function () {
  "use strict";

  // ---- state + auth --------------------------------------------------------
  const state = {
    token: localStorage.getItem("vo_token"),
    org: localStorage.getItem("vo_org"),
    email: localStorage.getItem("vo_email"),
    role: localStorage.getItem("vo_role"),
    orgName: localStorage.getItem("vo_org_name"),
  };
  const app = () => document.getElementById("app");

  function setAuth(token, org, email, role, orgName) {
    state.token = token; state.org = org; state.email = email; state.role = role || "";
    state.orgName = orgName || "";
    localStorage.setItem("vo_token", token);
    localStorage.setItem("vo_org", org);
    localStorage.setItem("vo_email", email || "");
    localStorage.setItem("vo_role", role || "");
    localStorage.setItem("vo_org_name", orgName || "");
  }
  function clearAuth() {
    state.token = state.org = state.email = state.role = state.orgName = null;
    ["vo_token", "vo_org", "vo_email", "vo_role", "vo_org_name"].forEach((k) => localStorage.removeItem(k));
  }

  // ---- roles (mirror of docs/07-security/access-control.md; the server enforces) ----
  const ROLE_RANK = { viewer: 0, analyst: 1, agent_manager: 2, admin: 3, owner: 4 };
  const ROLE_LABEL = { owner: "Owner", admin: "Admin", agent_manager: "Agent manager", analyst: "Analyst", viewer: "Viewer" };
  const rank = () => (state.role in ROLE_RANK ? ROLE_RANK[state.role] : -1);
  const can = {
    manageAgents: () => rank() >= 2,      // agents, knowledge, tools, phone numbers, goals
    manageMembers: () => rank() >= 3,     // invite / remove
    changeRoles: () => state.role === "owner",
    viewBilling: () => rank() >= 3,
    changeBilling: () => state.role === "owner",
    compliance: () => rank() >= 3,
    viewAudit: () => rank() >= 1,
  };

  // ---- api client ----------------------------------------------------------
  async function api(path, opts) {
    opts = opts || {};
    const headers = {};
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    if (opts.body) headers["Content-Type"] = "application/json";
    const res = await fetch(path, {
      method: opts.method || "GET",
      headers,
      body: opts.body ? JSON.stringify(opts.body) : null,
    });
    if (res.status === 401) { clearAuth(); location.hash = "#/login"; throw new Error("Session expired"); }
    if (res.status === 204) return null;
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("json")) { try { data = await res.json(); } catch (e) { data = null; } }
    else { data = await res.text(); }
    if (res.status === 403) {
      const who = ROLE_LABEL[state.role] ? " Your role: " + ROLE_LABEL[state.role] + "." : "";
      const detail = String((data && data.detail) || "You do not have permission to do that.").replace(/[.\s]*$/, ".");
      throw new Error(detail + who);
    }
    if (!res.ok) throw new Error((data && data.detail) || ("Request failed (" + res.status + ")"));
    return data;
  }

  // ---- tiny helpers --------------------------------------------------------
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function fmtDur(ms) {
    if (!ms) return "-";
    const s = Math.round(ms / 1000);
    return Math.floor(s / 60) + "m " + (s % 60) + "s";
  }
  function fmtDate(s) { return s ? String(s).replace("T", " ").slice(0, 19) : "-"; }
  function icon(name, size) {
    return '<span class="material-symbols-outlined" style="font-size:' + (size || 20) + 'px">' + name + "</span>";
  }
  function toast(msg, kind) {
    const t = document.createElement("div");
    const color = kind === "error" ? "bg-error text-on-error" : "bg-primary-container text-on-primary";
    t.className = "fixed bottom-6 right-6 z-50 px-4 py-3 rounded-lg shadow-lg text-sm " + color;
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 3200);
  }

  // shared css class strings (Stitch look)
  const C = {
    card: "bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm",
    btn: "inline-flex items-center gap-1.5 bg-primary-container text-on-primary px-4 py-2 rounded-xl text-sm font-medium hover:bg-primary transition-colors disabled:opacity-50",
    ghost: "inline-flex items-center gap-1.5 border border-outline-variant/50 px-4 py-2 rounded-xl text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors",
    input: "w-full rounded-xl border border-outline-variant/60 bg-surface px-3 py-2.5 text-sm outline-none focus:border-primary-container focus:ring-2 focus:ring-primary-container/20",
    label: "block text-xs font-medium text-on-surface-variant mb-1.5",
    th: "text-left px-4 py-3 text-xs font-medium text-on-surface-variant/70 border-b border-outline-variant/30 tracking-wide",
    td: "px-4 py-3 text-sm border-b border-outline-variant/15 last-of-type:border-0",
    h1: "text-2xl font-semibold tracking-tight text-on-surface",
    pill: "inline-block px-2.5 py-0.5 rounded-full text-xs font-medium bg-surface-container text-on-surface-variant",
  };

  function metric(label, value, sub) {
    return (
      '<div class="' + C.card + ' shadow-sm">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant">' + esc(label) + "</div>" +
      '<div class="text-3xl font-semibold mt-2">' + esc(value) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-1 min-h-[16px]">' + esc(sub || "") + "</div>" +
      "</div>"
    );
  }

  // ---- navigation ----------------------------------------------------------
  const NAV = [
    ["overview", "Overview", "dashboard"],
    ["agents", "Agents", "smart_toy"],
    ["calls", "Calls", "call"],
    ["requests", "Requests", "inbox"],
    ["analytics", "Performance", "speed"],
    ["knowledge", "Knowledge", "menu_book"],
    ["tools", "Tools", "build"],
    ["numbers", "Phone Numbers", "dialpad"],
    ["billing", "Billing", "receipt_long"],
    ["settings", "Settings", "settings"],
  ];

  function layout(active, contentHtml) {
    const nav = NAV.filter(([k]) => (k !== "billing" || can.viewBilling()) && (k !== "analytics" || can.viewAudit())).map(([k, label, ic]) => {
      const on = k === active;
      return (
        '<a href="#/' + k + '" class="flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-colors ' +
        (on
          ? "bg-primary-container/10 text-primary-container border-l-[3px] border-primary-container pl-[9px]"
          : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface border-l-[3px] border-transparent pl-[9px]") +
        '">' + icon(ic, 18) + "<span>" + label + "</span></a>"
      );
    }).join("");
    return (
      // h-screen + overflow-hidden locks the shell to the viewport so only
      // <main> scrolls. The sidebar stays fixed in place while content scrolls.
      '<div class="flex h-screen overflow-hidden">' +
      '<aside class="w-[240px] shrink-0 border-r border-outline-variant/30 bg-surface-container-lowest flex flex-col h-screen">' +
      '<div class="px-5 py-5 flex items-center gap-2.5">' +
      '<span class="material-symbols-outlined text-primary-container text-[22px]" style="font-variation-settings:\'FILL\' 1">graphic_eq</span>' +
      '<span class="font-bold text-base tracking-tight text-on-surface">VoiceOps</span></div>' +
      '<div class="mx-4 mb-3 h-px bg-outline-variant/20"></div>' +
      '<nav class="px-3 space-y-0.5 flex-1">' + nav + "</nav>" +
      '<div class="mx-4 mt-3 h-px bg-outline-variant/20"></div>' +
      '<div class="p-4 pb-5">' +
      '<div class="flex items-center gap-2.5 px-1 mb-2">' +
      '<div class="w-7 h-7 rounded-full bg-primary-container/15 flex items-center justify-center shrink-0">' +
      '<span class="text-primary-container text-xs font-semibold">' + esc((state.email || "?")[0].toUpperCase()) + '</span></div>' +
      '<div class="min-w-0"><div class="truncate text-xs font-medium text-on-surface">' + esc(state.email || "") + "</div>" +
      '<div class="text-[11px] text-on-surface-variant truncate" title="' + esc(state.orgName || "") + '">' +
      esc(ROLE_LABEL[state.role] || "Member") + (state.orgName ? " · " + esc(state.orgName) : "") + "</div></div></div>" +
      '<button id="logout" class="w-full mt-1 flex items-center justify-center gap-1.5 py-1.5 rounded-lg text-xs text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors">' + icon("logout", 15) + "Sign out</button>" +
      "</div></aside>" +
      '<main class="flex-1 overflow-auto bg-background"><div class="w-full px-8 py-7 max-w-[1500px]">' + contentHtml + "</div></main>" +
      "</div>"
    );
  }

  function pageHeader(title, actionHtml) {
    return (
      '<div class="flex items-center justify-between mb-6">' +
      '<h1 class="' + C.h1 + '">' + esc(title) + "</h1>" +
      (actionHtml || "") + "</div>"
    );
  }

  function bind(id, ev, fn) { const e = document.getElementById(id); if (e) e.addEventListener(ev, fn); }

  // Views are registered here; each is async (route, ...params) => renders into #app.
  const views = {};

  // ---- router --------------------------------------------------------------
  async function route() {
    const hash = location.hash || "#/overview";
    const parts = hash.replace(/^#\//, "").split("/");
    const name = parts[0] || "overview";
    const isAuthView = name === "login" || name === "signup";
    const isPublicView = name === "demo";  // self-serve demo: no account needed

    if (!state.token && !isAuthView && !isPublicView) { location.hash = "#/login"; return; }
    if (state.token && isAuthView) { location.hash = "#/overview"; return; }
    if (state.token && (!state.role || !state.orgName)) {
      try {
        const me = await api("/v1/auth/me");
        setAuth(state.token, me.organization_id, me.email, me.role, me.organization_name);
      } catch (e) { /* a 401 is handled by api(); anything else falls back to the stored role */ }
      if (!state.token) return;
    }

    // Hide icons while the view renders so the Material Symbols font has time
    // to resolve ligatures on newly injected DOM nodes before they're visible.
    // Revealed again after the view awaits + one rAF so the browser paints glyphs.
    document.documentElement.classList.add("icons-loading");

    const view = views[name] || views.overview;
    try {
      await view(parts.slice(1));
      if (state.token) bind("logout", "click", () => { clearAuth(); location.hash = "#/login"; });
    } catch (e) {
      toast(e.message || "Something went wrong", "error");
    }

    // Reveal icons after next paint — font ligatures resolve in the same frame
    // the new DOM is committed, so one rAF is sufficient.
    requestAnimationFrame(() => {
      document.documentElement.classList.remove("icons-loading");
    });
  }

  window.addEventListener("hashchange", route);
  window.addEventListener("DOMContentLoaded", route);

  // expose for view modules appended below
  window.__vo = { state, api, esc, fmtDur, fmtDate, icon, toast, C, metric, layout,
    pageHeader, bind, views, setAuth, clearAuth, app, can, rank, ROLE_LABEL, ROLE_RANK };
})();

/* ---- Auth views (login / signup) ---------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, setAuth, app, bind } = V;

  function authShell(title, subtitle, formHtml, footerHtml) {
    return (
      '<div class="min-h-screen flex">' +
      '<div class="w-full lg:w-1/2 flex flex-col min-h-screen bg-surface-container-lowest">' +
      '<header class="p-6 flex items-center gap-2">' +
      '<span class="material-symbols-outlined text-primary-container" style="font-variation-settings:\'FILL\' 1">graphic_eq</span>' +
      '<span class="font-bold text-lg">VoiceOps</span></header>' +
      '<main class="flex-grow flex items-center justify-center p-6"><div class="w-full max-w-[400px]">' +
      '<h1 class="text-3xl font-bold mb-1">' + esc(title) + "</h1>" +
      '<p class="text-on-surface-variant mb-6">' + esc(subtitle) + "</p>" +
      formHtml +
      '<div class="mt-6 text-center text-sm text-on-surface-variant">' + footerHtml + "</div>" +
      "</div></main></div>" +
      '<div class="hidden lg:flex w-1/2 bg-surface-container items-center justify-center p-12">' +
      '<div class="max-w-md text-center">' +
      '<span class="material-symbols-outlined text-primary-container" style="font-size:96px;opacity:.3">settings_voice</span>' +
      '<p class="text-lg mt-6 italic text-on-surface">"AI voice agents for Indian clinics -- Telugu, Hindi & English, at INR 3-4 a minute."</p>' +
      "</div></div></div>"
    );
  }

  const field = (id, label, type, ph) =>
    '<div class="mb-4"><label class="' + C.label + '" for="' + id + '">' + esc(label) + "</label>" +
    '<input id="' + id + '" type="' + type + '" placeholder="' + esc(ph || "") + '" class="' + C.input + '" /></div>';

  views.login = async function () {
    app().innerHTML = authShell(
      "Welcome back", "Sign in to manage your AI workforce.",
      field("email", "Email", "email", "doctor@clinic.com") +
        field("password", "Password", "password", "••••••••") +
        '<div id="err" class="text-error text-sm mb-3 min-h-[18px]"></div>' +
        '<button id="submit" class="' + C.btn + ' w-full justify-center py-3">Sign in</button>',
      'No account? <a href="#/signup" class="text-primary-container font-medium hover:underline">Create workspace</a>' +
      '<div class="mt-3 pt-3 border-t border-outline-variant/20">Just exploring? <a href="#/demo" class="text-primary-container font-medium hover:underline">Try a live demo</a> in 2 minutes, no account needed.</div>'
    );
    async function submit() {
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      document.getElementById("err").textContent = "";
      try {
        const r = await api("/v1/auth/login", { method: "POST", body: { email, password } });
        setAuth(r.access_token, r.organization_id, email, r.role || "", r.organization_name || "");
        location.hash = "#/overview";
      } catch (e) { document.getElementById("err").textContent = e.message; }
    }
    bind("submit", "click", submit);
    bind("password", "keydown", (e) => { if (e.key === "Enter") submit(); });
  };

  views.signup = async function () {
    app().innerHTML = authShell(
      "Create your workspace", "Start building your AI voice team.",
      field("org", "Workspace name", "text", "Apex Dental Clinic") +
        field("email", "Email", "email", "doctor@clinic.com") +
        field("password", "Password", "password", "at least 8 characters") +
        '<div id="err" class="text-error text-sm mb-3 min-h-[18px]"></div>' +
        '<button id="submit" class="' + C.btn + ' w-full justify-center py-3">Create workspace</button>',
      'Already have one? <a href="#/login" class="text-primary-container font-medium hover:underline">Sign in</a>' +
      '<div class="mt-3 pt-3 border-t border-outline-variant/20">Just exploring? <a href="#/demo" class="text-primary-container font-medium hover:underline">Try a live demo</a> in 2 minutes, no account needed.</div>'
    );
    async function submit() {
      const organization_name = document.getElementById("org").value.trim();
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      document.getElementById("err").textContent = "";
      try {
        const r = await api("/v1/auth/signup", {
          method: "POST", body: { organization_name, email, password } });
        setAuth(r.access_token, r.organization_id, email, "owner", organization_name);
        location.hash = "#/overview";
      } catch (e) { document.getElementById("err").textContent = e.message; }
    }
    bind("submit", "click", submit);
  };
})();

/* ---- Overview (business operations dashboard) --------------------------- */
(function () {
  // Overview — the clinic owner's daily front-desk summary.
  //
  // Written for someone who has never used a call-analytics product: every number has a
  // plain-language label and a one-line meaning, every section answers one question, and
  // anything that needs the owner's action is collected in one place. Data comes from
  // GET /v1/analytics/business (tenant-scoped, compared with the previous period).
  const V = window.__vo;
  const { api, esc, C, views, layout, app, fmtDur, bind, icon, state } = V;

  const RANGES = [["today", "Today"], ["7d", "Last 7 days"], ["30d", "Last 30 days"]];
  let curRange = localStorage.getItem("vo_ov_range") || "7d";
  if (!RANGES.some(([k]) => k === curRange)) curRange = "7d";
  // The range actually on screen: equals curRange unless the page widened an empty period.
  let shownRange = curRange;

  // Colours below were validated together with the dataviz palette checker (lightness band,
  // chroma floor, colour-vision separation, 3:1 contrast on white) in the order they appear.
  const SERIES = [
    { key: "ai", label: "Handled by the AI", color: "#4f46e5" },
    { key: "human", label: "Passed to your staff", color: "#ca8a04" },
    { key: "lost", label: "Failed or dropped", color: "#dc2626" },
  ];
  const OUTCOME = {
    "Completed": { label: "Completed", meaning: "The caller got what they needed", color: "#059669", icon: "check_circle", pill: "bg-secondary-container/50 text-secondary" },
    "Human Transfer": { label: "Passed to staff", meaning: "The AI handed the call to a person", color: "#ca8a04", icon: "phone_forwarded", pill: "bg-[#b45309]/10 text-[#b45309]" },
    "Partial": { label: "Partly handled", meaning: "Some of the request was completed", color: "#0891b2", icon: "adjust", pill: "bg-[#0891b2]/10 text-[#0e7490]" },
    "Callback not saved": { label: "Callback not saved", meaning: "The caller wanted a call back and none was saved", color: "#e11d48", icon: "phone_missed", pill: "bg-[#e11d48]/10 text-[#be123c]" },
    "Abandoned": { label: "Caller hung up", meaning: "The caller left before finishing", color: "#7c3aed", icon: "call_end", pill: "bg-[#7c3aed]/10 text-[#6d28d9]" },
    "Failed": { label: "Failed", meaning: "A technical problem ended the call", color: "#dc2626", icon: "error", pill: "bg-error/10 text-error" },
    "In Progress": { label: "In progress", meaning: "The call is still going on", color: "#4f46e5", icon: "pending", pill: "bg-primary-container/10 text-primary-container" },
  };
  const OUTCOME_ORDER = ["Completed", "Human Transfer", "Partial", "Callback not saved", "Abandoned", "Failed", "In Progress"];
  const LOST = new Set(["Failed", "Abandoned", "Callback not saved"]);

  // Goal names come from configuration (snake_case); show what the caller wanted instead.
  const GOAL_LABEL = {
    appointment_booking: "Book an appointment", book_appointment: "Book an appointment",
    faq_resolution: "Ask a question", faq: "Ask a question",
    lead_qualification: "New patient enquiry", order_support: "Order support",
    create_ticket: "Raise a request", reschedule_appointment: "Change an appointment",
    cancel_appointment: "Cancel an appointment", callback_request: "Ask for a callback",
  };
  const ACRONYMS = { faq: "FAQ", ai: "AI", id: "ID", sms: "SMS", otp: "OTP", emi: "EMI" };
  function humanize(s) {
    const words = String(s || "").replace(/[_-]+/g, " ").trim().split(/\s+/).filter(Boolean);
    return words.map((w, i) => ACRONYMS[w.toLowerCase()] ||
      (i === 0 ? w[0].toUpperCase() + w.slice(1).toLowerCase() : w.toLowerCase())).join(" ");
  }
  const goalLabel = (name) => GOAL_LABEL[String(name || "").toLowerCase()] || humanize(name);
  const LANG = { te: "Telugu", hi: "Hindi", "en-IN": "English", en: "English", "hi-IN": "Hindi", "te-IN": "Telugu" };

  // ---- formatters ------------------------------------------------------------
  function money(v, digits) {
    if (v == null || isNaN(v)) return "—";
    const d = digits == null ? 2 : digits;
    return "₹" + Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function num(v) { return v == null ? "—" : Number(v).toLocaleString("en-IN"); }
  function pctOf(a, b) { return b ? Math.round((a / b) * 100) : 0; }
  function fmtWhen(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return String(iso).slice(0, 16);
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    const time = d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true });
    return sameDay ? "Today, " + time : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" }) + ", " + time;
  }
  function fmtCaller(c) {
    if (!c || c === "unknown") return null;
    const s = String(c);
    if (/^\+91\d{10}$/.test(s)) return "+91 " + s.slice(3, 8) + " " + s.slice(8);
    return s;
  }
  function fmtMinutes(min) {
    if (min == null) return "—";
    if (min < 60) return Math.round(min) + " min";
    return (min / 60).toFixed(1) + " hrs";
  }
  function greeting() {
    const h = new Date().getHours();
    return h < 12 ? "Good morning" : (h < 17 ? "Good afternoon" : "Good evening");
  }
  function rangeLabel(range) {
    const end = new Date();
    const start = new Date();
    if (range === "7d") start.setDate(end.getDate() - 6);
    else if (range === "30d") start.setDate(end.getDate() - 29);
    const fmt = (dt) => dt.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
    return range === "today" ? "today, " + fmt(end) : fmt(start) + " – " + fmt(end) + " " + end.getFullYear();
  }
  function hourLabel(h) {
    if (h === 0) return "12 AM";
    if (h === 12) return "12 PM";
    return h < 12 ? h + " AM" : (h - 12) + " PM";
  }

  // ---- shared chrome ---------------------------------------------------------
  const CARD = "bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm h-full flex flex-col min-w-0";
  const CARD_AUTO = CARD.replace(" h-full", "");  // natural height, for cards stacked in a column
  const LINK = "text-xs font-medium text-primary-container hover:underline shrink-0 inline-flex items-center gap-0.5";
  const TH = "text-left px-3 py-2.5 text-[11px] font-medium uppercase tracking-wide text-on-surface-variant/70 border-b border-outline-variant/30 whitespace-nowrap";
  const TD = "px-3 py-3 text-sm align-middle";

  function cardHead(title, question, right) {
    return '<div class="flex items-start justify-between gap-4 mb-5">' +
      '<div class="min-w-0"><h2 class="font-semibold text-on-surface text-[15px] leading-tight">' + esc(title) + "</h2>" +
      (question ? '<div class="text-xs text-on-surface-variant mt-1">' + esc(question) + "</div>" : "") + "</div>" +
      (right || "") + "</div>";
  }
  function emptyBody(ic, title, text, linkHref, linkLabel) {
    return '<div class="flex-1 flex flex-col items-center justify-center text-center py-8">' +
      '<div class="w-11 h-11 rounded-full bg-surface-container flex items-center justify-center mb-3 text-on-surface-variant">' + icon(ic, 22) + "</div>" +
      '<div class="text-sm font-medium text-on-surface">' + esc(title) + "</div>" +
      '<p class="text-xs text-on-surface-variant mt-1 max-w-[240px] leading-relaxed">' + esc(text) + "</p>" +
      (linkHref ? '<a href="' + esc(linkHref) + '" class="' + LINK + ' mt-3">' + esc(linkLabel) + icon("arrow_forward", 14) + "</a>" : "") + "</div>";
  }
  function bar(pct, color, h) {
    return '<div class="rounded-full overflow-hidden bg-surface-container" style="height:' + (h || 6) + 'px">' +
      '<div class="h-full rounded-full" style="width:' + Math.max(0, Math.min(100, pct)) + "%;background:" + color + ';transition:width .3s"></div></div>';
  }
  function trend(kpi, unit) {
    if (!kpi || kpi.delta_pct == null) return '<span class="text-[11px] text-on-surface-variant/70">no earlier data to compare</span>';
    const up = kpi.delta_pct > 0;
    const cls = kpi.good == null ? "text-on-surface-variant" : (kpi.good ? "text-secondary" : "text-error");
    return '<span class="text-[11px] font-medium ' + cls + ' inline-flex items-center gap-0.5">' +
      icon(up ? "arrow_upward" : "arrow_downward", 13) + Math.abs(kpi.delta_pct) + "% " +
      '<span class="font-normal text-on-surface-variant/70">vs previous ' + esc(unit) + "</span></span>";
  }
  const periodNoun = () => shownRange === "today" ? "day" : (shownRange === "7d" ? "7 days" : "30 days");

  // ---- header + status strip -------------------------------------------------
  function rangeSelector() {
    return '<div class="inline-flex items-center bg-surface-container rounded-xl p-1 gap-0.5" role="group" aria-label="Time period">' +
      RANGES.map(([k, label]) =>
        '<button data-range="' + k + '" aria-pressed="' + (k === shownRange) + '" class="range-btn px-3.5 py-1.5 rounded-lg text-sm font-medium transition-all ' +
        (k === shownRange ? "bg-surface-container-lowest text-on-surface shadow-sm" : "text-on-surface-variant hover:text-on-surface") + '">' + label + "</button>"
      ).join("") + "</div>";
  }

  function header() {
    const name = state.orgName || "your clinic";
    return '<div class="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 mb-6">' +
      '<div class="min-w-0">' +
      '<div class="text-[11px] font-semibold uppercase tracking-[.12em] text-on-surface-variant/70">Overview</div>' +
      '<h1 class="text-2xl font-semibold tracking-tight text-on-surface mt-1">' + greeting() + ", " + esc(name) + "</h1>" +
      '<p class="text-sm text-on-surface-variant mt-1">What your AI receptionist did ' + esc(rangeLabel(shownRange)) + ".</p></div>" +
      '<div class="flex flex-wrap items-center gap-2 shrink-0">' + rangeSelector() +
      '<a href="#/demo" class="' + C.ghost + ' text-sm">' + icon("call", 17) + "Try a demo call</a>" +
      '<button id="ov_help" class="' + C.ghost + ' text-sm" aria-expanded="false">' + icon("help", 17) + "How to read this</button>" +
      "</div></div>";
  }

  // Plain-language glossary for first-time users; toggled from the header.
  function helpPanel() {
    const terms = [
      ["Calls answered", "Every call your AI receptionist picked up in this period. The comparison is with the period just before it."],
      ["Handled by the AI", "Calls finished without passing the caller to a person on your staff. Higher means the receptionist needs less help."],
      ["Appointments booked", "Callers who asked for an appointment and had one confirmed during the call."],
      ["Passed to your staff", "The receptionist transferred the call to a human, for example when the caller asked for a person or the question was outside its knowledge."],
      ["Spend and target", "What the calls cost in rupees, and the average cost per minute compared with your target rate."],
      ["Health", "A single score per agent that combines completed calls, goals achieved, calls handled without staff, and cost."],
    ];
    return '<div id="ov_help_panel" class="hidden mb-6 bg-primary-container/[.06] border border-primary-container/20 rounded-2xl p-5">' +
      '<div class="flex items-start justify-between gap-4 mb-3"><div><div class="font-semibold text-sm text-on-surface">How to read this page</div>' +
      '<div class="text-xs text-on-surface-variant mt-0.5">A quick guide to the words used here. Tap a card\'s heading anywhere on the page for the same explanations.</div></div>' +
      '<button id="ov_help_close" class="text-on-surface-variant hover:text-on-surface" aria-label="Close guide">' + icon("close", 18) + "</button></div>" +
      '<dl class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-x-8 gap-y-3">' +
      terms.map(([t, d]) => '<div><dt class="text-sm font-medium text-on-surface">' + esc(t) + '</dt><dd class="text-xs text-on-surface-variant mt-0.5 leading-relaxed">' + esc(d) + "</dd></div>").join("") +
      "</dl></div>";
  }

  function statusStrip(d) {
    const s = d.setup || {};
    const langs = (d.languages || []).map((l) => LANG[l.code] || l.label);
    const active = s.active_agents || 0;
    const live = active > 0;
    const facts = [];
    facts.push('<span class="inline-flex items-center gap-2"><span class="w-2 h-2 rounded-full ' + (live ? "bg-secondary" : "bg-outline-variant") + '"></span>' +
      '<span class="font-medium text-on-surface">' + (live ? "Receptionist active" : "No active receptionist") + "</span>" +
      '<span class="text-on-surface-variant">' + (s.agents ? " · " + s.agents + " agent" + (s.agents === 1 ? "" : "s") : "") + "</span></span>");
    facts.push('<span class="inline-flex items-center gap-1.5 text-on-surface-variant">' + icon("translate", 16) +
      (langs.length ? "Spoke " + esc(langs.join(", ")) : "Telugu, Hindi and English") + "</span>");
    if (d.plan) {
      const used = d.plan.used_minutes != null ? fmtMinutes(d.plan.used_minutes) + " of " + d.plan.included_minutes + " min used" : d.plan.included_minutes + " min included";
      facts.push('<span class="inline-flex items-center gap-1.5 text-on-surface-variant">' + icon("receipt_long", 16) + esc(d.plan.name) + " plan · " + esc(used) + "</span>");
    }
    if (s.has_phone === false) {
      facts.push('<a href="#/numbers" class="inline-flex items-center gap-1.5 text-[#b45309] font-medium hover:underline">' + icon("warning", 16) + "No phone number assigned yet</a>");
    }
    return '<div class="flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px] bg-surface-container-lowest border border-outline-variant/30 rounded-2xl px-5 py-3 mb-6">' +
      facts.join("") + "</div>";
  }

  // ---- headline tiles --------------------------------------------------------
  function tile(o) {
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-5 shadow-sm flex flex-col gap-3 min-w-0">' +
      '<div class="flex items-center justify-between gap-3">' +
      '<div class="flex items-center gap-2 text-[13px] text-on-surface-variant min-w-0"><span style="color:' + o.tint + '">' + icon(o.icon, 18) + "</span><span class=\"truncate\">" + esc(o.label) + "</span></div>" +
      (o.badge || "") + "</div>" +
      '<div class="text-[2rem] font-bold leading-none tracking-tight text-on-surface tabular-nums">' + o.value +
      (o.unit ? '<span class="text-base font-medium text-on-surface-variant ml-1">' + o.unit + "</span>" : "") + "</div>" +
      '<div class="text-xs text-on-surface-variant leading-relaxed">' + o.sub + "</div>" +
      '<div class="mt-auto pt-1">' + o.foot + "</div></div>";
  }

  function tiles(d) {
    const k = d.kpis, b = d.business || {}, cost = d.cost || {};
    const calls = k.calls_handled.value;
    const transfers = b.transfers || 0;
    const ai = calls - transfers;
    const cpm = cost.avg_cost_per_minute;
    const costWord = { below: "within your", warn: "close to your", over: "above your", na: "" }[cost.status] || "";
    const costCls = { below: "text-secondary", warn: "text-[#b45309]", over: "text-error", na: "text-on-surface-variant" }[cost.status] || "text-on-surface-variant";
    const booked = b.appointments_booked || 0, asked = b.appointments_requested || 0;
    return '<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-5 mb-6">' +
      tile({ label: "Calls answered", icon: "call", tint: "#4f46e5", value: num(calls),
        sub: ai === calls ? "All handled by the AI on its own" : num(ai) + " handled by the AI, " + num(transfers) + " passed to your staff",
        foot: trend(k.calls_handled, periodNoun()) }) +
      tile({ label: "Appointments booked", icon: "event_available", tint: "#006a61", value: num(booked),
        sub: asked ? "of " + num(asked) + " callers who asked for one (" + pctOf(booked, asked) + "%)" : "No caller asked for an appointment yet",
        foot: asked ? bar(pctOf(booked, asked), "#006a61") : '<span class="text-[11px] text-on-surface-variant/70">Bookings appear here as they happen</span>' }) +
      tile({ label: "Handled without your staff", icon: "support_agent", tint: "#3130c0", value: (k.containment_rate.value == null ? "—" : Math.round(k.containment_rate.value)), unit: "%",
        sub: transfers ? num(transfers) + " call" + (transfers === 1 ? " was" : "s were") + " passed to a person" : "Nobody on your staff had to step in",
        foot: trend(k.containment_rate, periodNoun()) }) +
      tile({ label: "Spend", icon: "currency_rupee", tint: "#b45309", value: money(cost.total_inr, 0),
        sub: cpm == null ? "Cost per minute appears after the first full call" :
          '<span class="' + costCls + ' font-medium">' + money(cpm) + " per minute</span> · " + costWord + " " + money(cost.target, 0) + " target",
        foot: trend(k.avg_cost_per_minute, periodNoun()) }) +
      "</div>";
  }

  // ---- needs your attention --------------------------------------------------
  function attentionItems(d) {
    const s = d.setup, b = d.business || {};
    const items = [];
    // Setup guidance needs the workspace readiness block; skip it when the API does not send one.
    if (s) {
      if (!s.agents) items.push({ sev: "setup", title: "Create your first agent", detail: "An agent is the receptionist that answers calls. Start from a clinic template.", href: "#/agents", label: "Create agent" });
      else if (!s.active_agents) items.push({ sev: "setup", title: "Activate an agent", detail: "Your agent is set up but not answering calls yet.", href: "#/agents", label: "Open agents" });
      if (!s.has_knowledge) items.push({ sev: "setup", title: "Add your clinic information", detail: "Opening hours, doctors, treatments and prices, so the receptionist answers correctly.", href: "#/knowledge", label: "Add knowledge" });
      if (!s.has_phone) items.push({ sev: "setup", title: "Assign a phone number", detail: "Patients cannot reach the receptionist until a number is connected to an agent.", href: "#/numbers", label: "Phone numbers" });
    }
    if (b.callbacks_requested) items.push({ sev: "high", title: num(b.callbacks_requested) + " caller" + (b.callbacks_requested === 1 ? " is" : "s are") + " waiting for a call back",
      detail: "The receptionist took their details. Return these calls today, then mark each one done.", href: "#/requests", label: "Open requests" });
    if (b.callbacks_missed) items.push({ sev: "high", title: num(b.callbacks_missed) + " caller" + (b.callbacks_missed === 1 ? "" : "s") + " asked to be called back and nothing was saved",
      detail: "Their number is on the call. Call them back before they go elsewhere.", href: "#/calls", label: "Open calls" });
    if (b.failed_calls) items.push({ sev: "high", title: num(b.failed_calls) + " call" + (b.failed_calls === 1 ? "" : "s") + " failed",
      detail: "A technical problem ended these calls. Open them to see what went wrong.", href: "#/calls", label: "Review calls" });
    const byId = {};
    (d.agents || []).forEach((a) => { byId[a.agent_id] = a; });
    (d.alerts || []).forEach((a) => {
      const m = /^#\/agents\/([^/]+)$/.exec((a.action && a.action.href) || "");
      const ag = m && byId[m[1]];
      if (ag) {
        items.push({ sev: "medium", title: ag.name + " needs a review",
          detail: Math.round(ag.success_rate) + "% of its calls completed, " + Math.round(ag.containment) + "% handled without staff. Health " + ag.health + " of 100.",
          href: a.action.href, label: "Open agent" });
      } else if (/cost/i.test(a.title)) {
        items.push({ sev: "high", title: "Calls are costing more than your target", detail: a.detail.replace(/INR/g, "₹"), href: "#/calls", label: "See calls" });
      } else if (/transfer/i.test(a.title)) {
        items.push({ sev: "medium", title: "More calls are being passed to your staff", detail: "Often a sign the receptionist is missing information. Add it to your knowledge.", href: "#/knowledge", label: "Update knowledge" });
      } else if (/goal/i.test(a.title)) {
        items.push({ sev: "medium", title: "Fewer callers are getting what they wanted", detail: a.detail, href: "#/agents", label: "Review agents" });
      }
    });
    return items;
  }

  function attentionCard(d) {
    const items = attentionItems(d);
    const SEV = { high: ["bg-error", "bg-error/10 text-error", "error"], medium: ["bg-[#b45309]", "bg-[#b45309]/10 text-[#b45309]", "warning"], setup: ["bg-primary-container", "bg-primary-container/10 text-primary-container", "checklist"] };
    const SHOW = 4;  // the first four stay visible; the rest unfold on request so the row stays compact
    const rows = items.map((it, i) => {
      const s = SEV[it.sev];
      return '<div class="flex items-start gap-3 py-3.5 border-b border-outline-variant/15 first:pt-0 last:border-0 last:pb-0' + (i >= SHOW ? " hidden ov-att-more" : "") + '">' +
        '<div class="w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ' + s[1] + '">' + icon(s[2], 18) + "</div>" +
        '<div class="min-w-0 flex-1"><div class="text-sm font-medium text-on-surface leading-snug">' + esc(it.title) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5 leading-relaxed">' + esc(it.detail) + "</div>" +
        '<a href="' + esc(it.href) + '" class="' + LINK + ' mt-2">' + esc(it.label) + icon("arrow_forward", 14) + "</a></div></div>";
    }).join("");
    const count = items.length ? '<span class="inline-flex items-center justify-center min-w-[22px] h-[22px] px-1.5 rounded-full text-[11px] font-semibold bg-[#b45309]/10 text-[#b45309] shrink-0">' + items.length + "</span>" : "";
    const more = items.length > SHOW
      ? '<button type="button" id="ov_att_more" class="' + LINK + ' pt-4">Show ' + (items.length - SHOW) + " more" + icon("expand_more", 16) + "</button>" : "";
    const body = items.length
      ? '<div class="flex-1">' + rows + "</div>" + more
      : '<div class="flex-1 flex flex-col items-center justify-center text-center py-8">' +
        '<div class="w-12 h-12 rounded-full bg-secondary-container/40 flex items-center justify-center mb-3 text-secondary">' + icon("check_circle", 24) + "</div>" +
        '<div class="text-sm font-medium text-on-surface">Nothing needs your attention</div>' +
        '<p class="text-xs text-on-surface-variant mt-1 max-w-[220px]">Callbacks, failed calls and setup steps will show up here.</p></div>';
    return '<div class="' + CARD + '">' + cardHead("Needs your attention", "Things to do today", count) + body + "</div>";
  }

  // ---- calls over time (stacked bars) ------------------------------------------
  function seriesOf(b) {
    const lost = b.failed || 0, human = b.transfers || 0;
    return { ai: Math.max(0, (b.calls || 0) - human - lost), human, lost, total: b.calls || 0 };
  }
  function niceStep(raw) {
    let p = 1;
    for (;;) { for (const m of [1, 2, 5]) if (m * p >= raw) return m * p; p *= 10; }
  }

  function renderChart(buckets) {
    const host = document.getElementById("ov_chart");
    if (!host) return;
    const W = Math.max(320, host.clientWidth || 800);
    // Fill whatever height the card gives us (the row's other card sets it), within sane bounds.
    const H = Math.max(240, Math.min(400, host.clientHeight || 240));
    const padL = 36, padR = 8, padT = 12, padB = 28;
    const n = buckets.length;
    const rows = buckets.map(seriesOf);
    const max = Math.max(1, ...rows.map((r) => r.total));
    const step = niceStep(max / 4);
    const yMax = Math.max(step, Math.ceil(max / step) * step);
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const slot = plotW / Math.max(1, n);
    const bw = Math.max(4, Math.min(28, slot * 0.62));
    const x = (i) => padL + slot * i + (slot - bw) / 2;
    const y = (v) => padT + (1 - v / yMax) * plotH;
    const f = (v) => v.toFixed(1);
    let s = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" class="block" style="max-width:100%" role="img" aria-label="Calls per ' + (shownRange === "today" ? "hour" : "day") + '">';
    for (let v = 0; v <= yMax + 1e-9; v += step) {
      s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + f(y(v)) + '" y2="' + f(y(v)) + '" stroke="#e8ecf5"/>';
      s += '<text x="' + (padL - 8) + '" y="' + f(y(v) + 3.5) + '" text-anchor="end" font-size="11" fill="#8a8ba0" style="font-variant-numeric:tabular-nums">' + v + "</text>";
    }
    s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + f(y(0)) + '" y2="' + f(y(0)) + '" stroke="#d5d9e6"/>';
    const lstep = n <= 8 ? 1 : Math.ceil(n / Math.max(3, Math.floor(plotW / 64)));
    buckets.forEach((b, i) => {
      const last = i === n - 1;
      if (!last && (i % lstep !== 0 || x(i) > x(n - 1) - 50)) return;
      s += '<text x="' + f(x(i) + bw / 2) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="11" fill="#8a8ba0">' + esc(b.label) + "</text>";
    });
    rows.forEach((r, i) => {
      let base = 0;
      const present = SERIES.filter((sr) => r[sr.key]);
      present.forEach((sr, j) => {
        const v = r[sr.key];
        const top = y(base + v), bottom = y(base);
        const h = Math.max(1.5, bottom - top - (base ? 2 : 0));  // 2px surface gap between stacked fills
        const topmost = j === present.length - 1;
        // Only the top of the stack is rounded, so segments read as one bar, not stacked pills.
        s += topmost
          ? '<path d="M' + f(x(i)) + ' ' + f(bottom) + ' v' + f(-(h - 3)) + ' q0 -3 3 -3 h' + f(bw - 6) + ' q3 0 3 3 v' + f(h - 3) + ' z" fill="' + sr.color + '"/>'
          : '<rect x="' + f(x(i)) + '" y="' + f(bottom - h) + '" width="' + f(bw) + '" height="' + f(h) + '" fill="' + sr.color + '"/>';
        base += v;
      });
    });
    // Hover layer: one hit column per bucket, highlighted column + tooltip via JS.
    s += '<rect id="ov_chart_hl" x="0" y="' + padT + '" width="' + f(slot) + '" height="' + f(plotH) + '" fill="#4f46e5" fill-opacity="0.06" style="display:none;pointer-events:none"/>';
    s += '<rect id="ov_chart_hit" x="' + padL + '" y="' + padT + '" width="' + f(plotW) + '" height="' + f(plotH) + '" fill="transparent" style="cursor:crosshair"/>';
    s += "</svg>";
    host.innerHTML = s + '<div id="ov_chart_tip" style="display:none;position:absolute;top:4px;left:0;pointer-events:none;background:#ffffff;border:1px solid #d9dde9;border-radius:10px;box-shadow:0 6px 20px rgba(11,28,48,.10);padding:8px 10px;font-size:12px;min-width:170px;z-index:5"></div>';
    bindChartHover(buckets, rows, { slot, padL, n, W });
  }

  function bindChartHover(buckets, rows, g) {
    const host = document.getElementById("ov_chart"), hit = document.getElementById("ov_chart_hit");
    const hl = document.getElementById("ov_chart_hl"), tip = document.getElementById("ov_chart_tip");
    if (!host || !hit) return;
    let cur = -1;
    function showAt(i) {
      cur = i;
      hl.setAttribute("x", (g.padL + g.slot * i).toFixed(1));
      hl.style.display = "";
      tip.replaceChildren();
      const head = document.createElement("div");
      head.textContent = buckets[i].label + " · " + rows[i].total + " call" + (rows[i].total === 1 ? "" : "s");
      head.style.cssText = "font-weight:600;color:#0b1c30;margin-bottom:4px";
      tip.appendChild(head);
      SERIES.forEach((sr) => {
        const r = document.createElement("div");
        r.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:14px;padding:2px 0";
        const left = document.createElement("span");
        left.style.cssText = "display:inline-flex;align-items:center;gap:6px;color:#464555";
        const key = document.createElement("span");
        key.style.cssText = "display:inline-block;width:10px;height:10px;border-radius:2px;background:" + sr.color;
        const name = document.createElement("span");
        name.textContent = sr.label;
        left.append(key, name);
        const val = document.createElement("span");
        val.textContent = String(rows[i][sr.key]);
        val.style.cssText = "font-weight:600;color:#0b1c30;font-variant-numeric:tabular-nums";
        r.append(left, val);
        tip.appendChild(r);
      });
      tip.style.display = "block";
      const sr = host.querySelector("svg").getBoundingClientRect();
      const scale = sr.width / g.W;
      const cx = (g.padL + g.slot * (i + 0.5)) * scale;
      const tw = tip.offsetWidth || 170;
      let left = cx + 14;
      if (left + tw > sr.width - 4) left = cx - tw - 14;
      tip.style.left = Math.max(0, left) + "px";
    }
    function hide() { cur = -1; hl.style.display = "none"; tip.style.display = "none"; }
    hit.addEventListener("mousemove", (evt) => {
      const rect = hit.getBoundingClientRect();
      const frac = rect.width ? (evt.clientX - rect.left) / rect.width : 0;
      showAt(Math.max(0, Math.min(g.n - 1, Math.floor(frac * g.n))));
    });
    hit.addEventListener("mouseleave", hide);
    host.addEventListener("keydown", (evt) => {
      if (evt.key === "ArrowRight") { evt.preventDefault(); showAt(Math.min(g.n - 1, (cur < 0 ? -1 : cur) + 1)); }
      else if (evt.key === "ArrowLeft") { evt.preventDefault(); showAt(Math.max(0, (cur < 0 ? g.n : cur) - 1)); }
      else if (evt.key === "Escape") hide();
    });
    host.addEventListener("blur", hide);
  }

  let resizeObs = null;
  function watchResize(buckets) {
    if (resizeObs) { resizeObs.disconnect(); resizeObs = null; }
    const host = document.getElementById("ov_chart");
    if (!host || !window.ResizeObserver) return;
    let lastW = host.clientWidth, lastH = host.clientHeight;
    resizeObs = new ResizeObserver(() => {
      const w = host.clientWidth, h = host.clientHeight;
      if (Math.abs(w - lastW) > 8 || Math.abs(h - lastH) > 8) { lastW = w; lastH = h; renderChart(buckets); }
    });
    resizeObs.observe(host);
  }

  // Three sentences a newcomer can act on, computed from the same buckets as the chart.
  function chartTakeaways(buckets) {
    const n = buckets.length;
    const total = buckets.reduce((s, b) => s + (b.calls || 0), 0);
    if (!n || !total) return "";
    const unit = shownRange === "today" ? "hour" : "day";
    let peak = 0;
    buckets.forEach((b, i) => { if ((b.calls || 0) > (buckets[peak].calls || 0)) peak = i; });
    const quiet = buckets.filter((b) => !(b.calls || 0)).length;
    const avg = total / n;
    const cell = (label, value, hint) =>
      '<div class="min-w-0"><div class="text-[11px] uppercase tracking-wide text-on-surface-variant/70">' + label + "</div>" +
      '<div class="text-sm font-semibold text-on-surface mt-0.5 tabular-nums truncate">' + value + "</div>" +
      '<div class="text-[11px] text-on-surface-variant mt-0.5 truncate">' + hint + "</div></div>";
    return '<div class="grid grid-cols-3 gap-4 mt-5 pt-4 border-t border-outline-variant/15">' +
      cell("Busiest " + unit, esc(buckets[peak].label), (buckets[peak].calls || 0) + " call" + ((buckets[peak].calls || 0) === 1 ? "" : "s")) +
      cell("Average", (avg >= 10 ? Math.round(avg) : avg.toFixed(1)) + " a " + unit, total + " calls over " + n + " " + unit + "s") +
      cell("Quiet " + unit + "s", quiet + " of " + n, quiet ? "no calls at all" : "the phone rang every " + unit) +
      "</div>";
  }

  function activityCard(d) {
    const buckets = d.timeseries.buckets || [];
    const totals = { ai: 0, human: 0, lost: 0 };
    buckets.forEach((b) => { const r = seriesOf(b); totals.ai += r.ai; totals.human += r.human; totals.lost += r.lost; });
    const all = totals.ai + totals.human + totals.lost;
    const legend = '<div class="flex flex-wrap gap-x-5 gap-y-1.5 mb-4">' + SERIES.map((sr) =>
      '<span class="inline-flex items-center gap-1.5 text-xs text-on-surface-variant"><span style="width:10px;height:10px;border-radius:2px;background:' + sr.color + '"></span>' +
      esc(sr.label) + ' <span class="font-semibold text-on-surface tabular-nums">' + totals[sr.key] + "</span>" +
      (all ? '<span class="text-on-surface-variant/60 tabular-nums">' + pctOf(totals[sr.key], all) + "%</span>" : "") + "</span>").join("") + "</div>";
    return '<div class="' + CARD + '">' +
      cardHead("Calls over time", "How busy the phone was, " + (shownRange === "today" ? "hour by hour" : "day by day")) +
      legend +
      '<div id="ov_chart" class="relative flex-1 min-h-[240px] outline-none focus-visible:ring-2 focus-visible:ring-primary-container/30 rounded-lg" tabindex="0" aria-label="Calls over time. Use the arrow keys to read each bar."></div>' +
      chartTakeaways(buckets) +
      "</div>";
  }

  // ---- how calls ended / languages / busiest hours -------------------------------
  function outcomesCard(d) {
    const outcomes = d.outcomes || {};
    const total = OUTCOME_ORDER.reduce((s, k) => s + (outcomes[k] || 0), 0);
    const rows = OUTCOME_ORDER.filter((k) => outcomes[k]).map((k) => {
      const m = OUTCOME[k], n = outcomes[k], p = pctOf(n, total);
      return '<div class="py-2.5 first:pt-0 last:pb-0">' +
        '<div class="flex items-center justify-between gap-3 mb-1.5">' +
        '<span class="inline-flex items-center gap-2 text-sm text-on-surface min-w-0"><span style="width:10px;height:10px;border-radius:2px;flex-shrink:0;background:' + m.color + '"></span>' + esc(m.label) + "</span>" +
        '<span class="text-sm tabular-nums shrink-0"><span class="font-semibold text-on-surface">' + n + '</span> <span class="text-on-surface-variant">· ' + p + "%</span></span></div>" +
        bar(p, m.color) +
        '<div class="text-[11px] text-on-surface-variant mt-1">' + esc(m.meaning) + "</div></div>";
    }).join("");
    return '<div class="' + CARD + '">' + cardHead("How calls ended", "What happened on each call") +
      (total ? '<div class="flex-1 divide-y divide-outline-variant/15">' + rows + "</div>" : emptyBody("call_end", "No calls yet", "Outcomes appear once the receptionist has answered calls.")) + "</div>";
  }

  function languagesCard(d) {
    const langs = d.languages || [];
    const total = langs.reduce((s, l) => s + l.calls, 0);
    const rows = langs.map((l) => '<div class="py-2.5 first:pt-0 last:pb-0">' +
      '<div class="flex items-center justify-between gap-3 mb-1.5"><span class="text-sm text-on-surface">' + esc(LANG[l.code] || l.label || l.code) + "</span>" +
      '<span class="text-sm tabular-nums"><span class="font-semibold text-on-surface">' + l.calls + '</span> <span class="text-on-surface-variant">· ' + pctOf(l.calls, total) + "%</span></span></div>" +
      bar(pctOf(l.calls, total), "#4f46e5") + "</div>").join("");
    return '<div class="' + CARD + '">' + cardHead("Languages callers used", "The receptionist replies in the caller's language") +
      (total ? '<div class="flex-1 divide-y divide-outline-variant/15">' + rows + "</div>" +
        '<div class="text-[11px] text-on-surface-variant mt-4 pt-3 border-t border-outline-variant/15">Telugu, Hindi and English are supported, including mixed sentences.</div>'
        : emptyBody("translate", "No calls yet", "You will see which languages your callers prefer.")) + "</div>";
  }

  function hoursCard(d) {
    const hours = d.hours || [];
    const total = hours.reduce((s, v) => s + v, 0);
    const max = Math.max(1, ...hours);
    let peak = 0;
    hours.forEach((v, i) => { if (v > hours[peak]) peak = i; });
    // Busiest three-hour window: the range most worth staffing or extending hours for.
    let bestStart = 0, best = -1;
    for (let i = 0; i < 22; i++) { const w = (hours[i] || 0) + (hours[i + 1] || 0) + (hours[i + 2] || 0); if (w > best) { best = w; bestStart = i; } }
    const bars = '<div class="flex items-end gap-[3px] h-24" role="img" aria-label="Calls by hour of the day">' +
      hours.map((v, h) => '<div class="flex-1 rounded-t" title="' + esc(hourLabel(h) + ": " + v + " call" + (v === 1 ? "" : "s")) + '" style="height:' + Math.max(v ? 8 : 2, Math.round((v / max) * 96)) + "px;background:" + (v ? (h >= bestStart && h < bestStart + 3 ? "#4f46e5" : "#a5b4fc") : "#e8ecf5") + '"></div>').join("") + "</div>" +
      '<div class="flex justify-between text-[10px] text-on-surface-variant mt-1.5"><span>12 AM</span><span>6 AM</span><span>12 PM</span><span>6 PM</span><span>11 PM</span></div>';
    const note = total >= 5
      ? '<div class="mt-4 pt-3 border-t border-outline-variant/15 text-xs text-on-surface-variant"><span class="font-medium text-on-surface">Busiest between ' + hourLabel(bestStart) + " and " + hourLabel(bestStart + 3) + "</span> · " + best + " of " + total + " calls. Useful for planning staff and opening hours.</div>"
      : '<div class="mt-4 pt-3 border-t border-outline-variant/15 text-xs text-on-surface-variant">A pattern appears after a few more calls.</div>';
    return '<div class="' + CARD + '">' + cardHead("Busiest hours", "When patients call, in Indian time") +
      (total ? '<div class="flex-1 flex flex-col justify-end">' + bars + "</div>" + note : emptyBody("schedule", "No calls yet", "Peak calling hours will show here.")) + "</div>";
  }

  // ---- what callers wanted / recent calls / agents / spend ----------------------
  function goalsCard(goals) {
    const list = (goals || []).slice().sort((a, b) => b.total - a.total);
    const rows = list.map((g) => {
      const c = g.completion_rate >= 80 ? "#059669" : (g.completion_rate >= 50 ? "#ca8a04" : "#dc2626");
      return '<div class="py-3 first:pt-0 last:pb-0">' +
        '<div class="flex items-baseline justify-between gap-3 mb-1.5">' +
        '<span class="text-sm font-medium text-on-surface min-w-0 leading-snug">' + esc(goalLabel(g.name)) + "</span>" +
        '<span class="text-sm font-semibold text-on-surface tabular-nums shrink-0">' + Math.round(g.completion_rate) + "%</span></div>" +
        bar(g.completion_rate, c) +
        '<div class="text-[11px] text-on-surface-variant mt-1.5 tabular-nums">' + g.completed + " of " + g.total + " caller" + (g.total === 1 ? "" : "s") + " got it done</div></div>";
    }).join("");
    return '<div class="' + CARD_AUTO + '">' + cardHead("What callers wanted", "And how often the receptionist finished the job") +
      (list.length ? '<div class="divide-y divide-outline-variant/15">' + rows + "</div>" +
        '<div class="text-[11px] text-on-surface-variant mt-4 pt-3 border-t border-outline-variant/15">Green means most callers got it done; red means it needs a look.</div>'
        : emptyBody("track_changes", "No goals tracked yet", "Give your agent goals such as booking appointments, and progress shows here.", "#/agents", "Open agents")) + "</div>";
  }

  function outcomeChip(o) {
    const m = OUTCOME[o] || { label: o || "—", pill: "bg-surface-container text-on-surface-variant", icon: "circle" };
    return '<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium whitespace-nowrap ' + m.pill + '">' + icon(m.icon, 13) + esc(m.label) + "</span>";
  }

  function recentCard(calls) {
    const list = (calls || []).slice(0, 8);
    const rows = list.map((c) => {
      const caller = fmtCaller(c.caller);
      const lang = c.language ? (LANG[c.language] || c.language) : null;
      return '<tr class="cursor-pointer hover:bg-surface-container/30 transition-colors" onclick="location.hash=\'#/calls/' + esc(c.id) + '\'">' +
        '<td class="' + TD + '"><div class="text-sm font-medium tabular-nums ' + (caller ? "text-on-surface" : "text-on-surface-variant italic") + '">' + esc(caller || "Unknown number") + "</div>" +
        '<div class="text-[11px] text-on-surface-variant mt-0.5">' + esc(fmtWhen(c.time)) + (lang ? " · " + esc(lang) : "") + "</div></td>" +
        '<td class="' + TD + ' text-on-surface-variant">' + (c.goal && c.goal !== "-" ? esc(goalLabel(c.goal)) : '<span class="text-on-surface-variant/60">General enquiry</span>') + "</td>" +
        '<td class="' + TD + '">' + outcomeChip(c.outcome) + "</td>" +
        '<td class="' + TD + ' tabular-nums whitespace-nowrap text-on-surface-variant text-right">' + fmtDur(c.duration_ms) + "</td></tr>";
    }).join("");
    const head = "<tr>" + [["Caller", ""], ["Wanted to", ""], ["Result", ""], ["Length", " text-right"]]
      .map(([h, extra]) => '<th class="' + TH + extra + '">' + h + "</th>").join("") + "</tr>";
    const body = list.length
      ? '<div class="overflow-x-auto -mx-3 flex-1"><table class="w-full"><thead>' + head + '</thead><tbody class="divide-y divide-outline-variant/15">' + rows + "</tbody></table></div>"
      : emptyBody("call", "No calls in this period", "The latest conversations will be listed here.");
    return '<div class="' + CARD + '">' + cardHead("Recent calls", "Tap a call to hear it and read the transcript", '<a href="#/calls" class="' + LINK + '">All calls' + icon("arrow_forward", 14) + "</a>") + body + "</div>";
  }

  // Every agent in the workspace (from /v1/analytics/agents), not only those that took calls,
  // so a newly created receptionist is visible here from day one.
  const AGENT_STATUS = {
    active: ["#006a61", "Answering calls", "bg-secondary-container/50 text-secondary"],
    needs_attention: ["#b45309", "Needs review", "bg-[#b45309]/10 text-[#b45309]"],
    paused: ["#777587", "Paused", "bg-surface-container text-on-surface-variant"],
    ready: ["#4f46e5", "Ready to go live", "bg-primary-container/10 text-primary-container"],
    draft: ["#c7c4d8", "Being set up", "bg-surface-container text-on-surface-variant"],
  };
  function agentsCard(roster, fallback) {
    let list = roster && Array.isArray(roster.agents) ? roster.agents : null;
    if (!list) {
      list = (fallback || []).map((a) => ({ agent_id: a.agent_id, name: a.name, status: a.needs_attention ? "needs_attention" : "active",
        calls: a.calls, containment_rate: a.containment, phone_number: null }));
    }
    const rows = list.slice(0, 6).map((a) => {
      const st = AGENT_STATUS[a.status] || AGENT_STATUS.draft;
      const ini = String(a.name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
      const facts = [];
      facts.push(a.phone_number ? fmtCaller(a.phone_number) : "No number yet");
      facts.push(a.calls + " call" + (a.calls === 1 ? "" : "s"));
      if (a.calls > 0 && a.containment_rate != null) facts.push(Math.round(a.containment_rate) + "% handled without staff");
      return '<a href="#/agents/' + esc(a.agent_id) + '" class="flex items-center gap-4 py-3 px-2 -mx-2 rounded-xl hover:bg-surface-container/40 transition-colors border-b border-outline-variant/15 last:border-0 xl:[&:nth-last-child(2)]:border-0">' +
        '<div class="w-9 h-9 rounded-lg bg-primary-container/10 text-primary-container text-[11px] font-semibold flex items-center justify-center shrink-0">' + esc(ini) + "</div>" +
        '<div class="min-w-0 flex-1"><div class="text-sm font-medium text-on-surface truncate">' + esc(a.name) + "</div>" +
        '<div class="text-[11px] text-on-surface-variant mt-0.5 truncate">' + esc(facts.join(" · ")) + "</div></div>" +
        '<span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium shrink-0 ' + st[2] + '"><span style="width:6px;height:6px;border-radius:9999px;background:' + st[0] + '"></span>' + st[1] + "</span></a>";
    }).join("");
    return '<div class="' + CARD_AUTO + '">' + cardHead("Your agents", "Each agent is one receptionist with its own phone number", '<a href="#/agents" class="' + LINK + '">Manage agents' + icon("arrow_forward", 14) + "</a>") +
      (list.length ? '<div class="grid grid-cols-1 xl:grid-cols-2 xl:gap-x-10">' + rows + "</div>" : emptyBody("smart_toy", "No agents yet", "Create an agent to start answering calls.", "#/agents", "Create agent")) + "</div>";
  }

  function spendCard(d) {
    const cost = d.cost || {}, b = d.business || {}, k = d.kpis;
    const cpm = cost.avg_cost_per_minute;
    const st = { below: ["#059669", "Within target"], warn: ["#ca8a04", "Close to the limit"], over: ["#dc2626", "Above the limit"], na: ["#c7c4d8", "No data yet"] }[cost.status] || ["#c7c4d8", "No data yet"];
    const fillPct = cpm == null ? 0 : Math.min(100, Math.round((cpm / cost.hard_limit) * 100));
    const targetPct = Math.round((cost.target / cost.hard_limit) * 100);
    const line = (label, value, hint) =>
      '<div class="flex items-center justify-between gap-3 py-2.5 border-b border-outline-variant/15 last:border-0 last:pb-0">' +
      '<span class="text-sm text-on-surface-variant">' + label + (hint ? '<span class="block text-[11px] text-on-surface-variant/70">' + hint + "</span>" : "") + "</span>" +
      '<span class="text-sm font-semibold tabular-nums text-on-surface shrink-0">' + value + "</span></div>";
    const booked = b.appointments_booked || 0;
    return '<div class="' + CARD_AUTO + '">' + cardHead("Spend", "What the calls cost this period") +
      '<div class="text-[2rem] font-bold text-on-surface leading-none tracking-tight tabular-nums">' + money(cost.total_inr) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-1.5">for ' + fmtMinutes(d.minutes) + " of calls" + (d.plan ? " on the " + esc(d.plan.name) + " plan" : "") + "</div>" +
      '<div class="mt-6"><div class="flex items-center justify-between text-xs mb-2"><span class="text-on-surface-variant">Cost per minute</span>' +
      '<span class="font-semibold" style="color:' + st[0] + '">' + (cpm == null ? "—" : money(cpm) + " · " + st[1]) + "</span></div>" +
      '<div class="relative pt-4"><span class="absolute top-0 text-[10px] text-on-surface-variant whitespace-nowrap" style="left:' + targetPct + '%;transform:translateX(-100%)">target ' + money(cost.target, 0) + "</span>" +
      '<div class="relative h-2 rounded-full" style="background:' + st[0] + '22"><div class="h-2 rounded-full" style="width:' + fillPct + "%;background:" + st[0] + '"></div>' +
      '<div class="absolute -top-1 w-0.5 h-4 rounded" style="left:' + targetPct + '%;background:#464555"></div></div>' +
      '<div class="flex justify-between text-[10px] text-on-surface-variant mt-1.5"><span>₹0</span><span>limit ' + money(cost.hard_limit, 0) + "</span></div></div>" +
      (cost.metered_calls ? '<div class="text-[11px] text-on-surface-variant mt-2">Measured over ' + cost.metered_calls + " metered call" + (cost.metered_calls === 1 ? "" : "s") +
        " (" + fmtMinutes(cost.metered_minutes) + ")" + (cost.unmetered_calls ? "; " + cost.unmetered_calls + " older call" + (cost.unmetered_calls === 1 ? "" : "s") + " without usage data excluded" : "") + "</div>" : "") +
      "</div>" +
      (cost.per_minute ? '<div class="mt-4 pt-2 border-t border-outline-variant/15">' +
        '<div class="text-xs font-medium text-on-surface mb-1">What a minute is made of</div>' +
        // Each service on its own line: they are bought separately and priced in different units
        // (transcription by the second, synthesis by the character, the model by the token), so a
        // merged "speech" row cannot tell you which one to go after.
        line("Telephony", money(cost.per_minute.telephony) + "/min") +
        line("Transcription (speech to text)", money(cost.per_minute.stt) + "/min") +
        line("Voice (text to speech)", money(cost.per_minute.tts) + "/min") +
        line("Language model", money(cost.per_minute.model) + "/min") +
        line("Tools", money(cost.per_minute.tools) + "/min",
             cost.per_minute.tools ? "" : "built-in tools use our own database") +
        line("Platform (LiveKit, compute)", money(cost.per_minute.platform) + "/min") +
        line("Everything except telephony", money(cost.excluding_telephony_per_minute) + "/min") +
        '<p class="text-[11px] text-on-surface-variant mt-2 leading-relaxed">Transcription, voice and ' +
        "the language model are billed at Sarvam's published rates. Telephony and platform are " +
        "per-deployment estimates until your own invoices replace them.</p>" +
        "</div>" : "") +
      '<div class="mt-5 pt-2 border-t border-outline-variant/15">' +
      line("Per appointment booked", booked ? money(cost.total_inr / booked) : "—", booked ? "" : "no bookings this period") +
      line("Per completed call", money(cost.cost_per_successful_outcome)) +
      line("Average call length", fmtDur(k.avg_call_duration_ms.value)) +
      "</div></div>";
  }

  // ---- first-run state ------------------------------------------------------
  function gettingStarted(d) {
    const s = d.setup || {};
    const steps = [
      ["Create an agent", "The receptionist that answers your calls. Start from the clinic template.", !!s.agents, "#/agents"],
      ["Add your clinic information", "Hours, doctors, treatments, prices and policies it should know.", !!s.has_knowledge, "#/knowledge"],
      ["Connect a phone number", "Patients call this number and the receptionist answers.", !!s.has_phone, "#/numbers"],
      ["Make a test call", "Hear how it sounds before your patients do.", !!s.has_calls, "#/demo"],
    ];
    const done = steps.filter((x) => x[2]).length;
    return '<div class="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">' +
      '<div class="lg:col-span-7 ' + CARD + '">' +
      cardHead("Set up your AI receptionist", done + " of " + steps.length + " steps done") +
      '<ol class="flex-1">' + steps.map(([t, dsc, ok, href], i) =>
        '<li class="flex items-start gap-3 py-3.5 border-b border-outline-variant/15 first:pt-0 last:border-0 last:pb-0">' +
        '<div class="w-7 h-7 rounded-full flex items-center justify-center shrink-0 text-[12px] font-semibold ' + (ok ? "bg-secondary-container/60 text-secondary" : "bg-surface-container text-on-surface-variant") + '">' + (ok ? icon("check", 16) : (i + 1)) + "</div>" +
        '<div class="min-w-0 flex-1"><div class="text-sm font-medium ' + (ok ? "text-on-surface-variant line-through decoration-outline-variant" : "text-on-surface") + '">' + esc(t) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(dsc) + "</div></div>" +
        (ok ? "" : '<a href="' + href + '" class="' + C.btn + ' text-xs py-1.5 px-3 shrink-0">Do this</a>') + "</li>").join("") + "</ol></div>" +
      '<div class="lg:col-span-5 ' + CARD + '">' + cardHead("What you will see here", "Once calls start coming in") +
      '<ul class="flex-1 text-sm text-on-surface-variant space-y-3">' +
      [["call", "How many calls were answered, and how many the AI handled on its own"],
        ["event_available", "Appointments booked and callers waiting for a call back"],
        ["translate", "Which languages your patients speak and when they call"],
        ["currency_rupee", "What it cost, against your per-minute target"]].map(([ic, t]) =>
        '<li class="flex items-start gap-3"><span class="text-primary-container mt-0.5">' + icon(ic, 18) + "</span><span>" + esc(t) + "</span></li>").join("") + "</ul>" +
      '<a href="#/demo" class="' + C.ghost + ' text-sm mt-5 self-start">' + icon("call", 17) + "Try a live demo now</a></div></div>";
  }

  function notice(text) {
    return '<div class="flex items-center gap-2 text-xs text-on-surface-variant bg-surface-container-low border border-outline-variant/20 rounded-xl px-4 py-2.5 mb-6">' +
      icon("info", 16) + "<span>" + esc(text) + "</span></div>";
  }

  // ---- page ------------------------------------------------------------------
  views.overview = async function () {
    const shell = (body) => layout("overview", header() + helpPanel() + '<div id="ov" class="text-on-surface-variant text-sm">' + body + "</div>");
    shownRange = curRange;
    app().innerHTML = shell("Loading your overview…");
    bindHeader();

    let d, roster = null, note = "";
    try {
      [d, roster] = await Promise.all([
        api("/v1/analytics/business?range=" + curRange),
        api("/v1/analytics/agents?range=30d").catch(() => null),
      ]);
      // Nothing in the chosen period but calls exist: show the wider period instead of zeros.
      if (d.kpis.calls_handled.value === 0 && d.setup && d.setup.has_calls && curRange !== "30d") {
        const wide = await api("/v1/analytics/business?range=30d");
        if (wide.kpis.calls_handled.value > 0) {
          note = "No calls " + (curRange === "today" ? "today" : "in the last 7 days") + ", so the last 30 days are shown instead.";
          d = wide;
          shownRange = "30d";
          app().innerHTML = shell("");  // header and range toggle now match the data on screen
          bindHeader();
        }
      }
    } catch (e) {
      document.getElementById("ov").innerHTML = '<div class="' + C.card + ' text-sm text-error">' + esc(e.message) + "</div>";
      return;
    }

    const host = document.getElementById("ov");
    if (d.kpis.calls_handled.value === 0) {
      host.innerHTML = statusStrip(d) + gettingStarted(d);
      return;
    }
    const grid = (cols) => '<div class="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">' + cols.map(([span, html]) => '<div class="lg:col-span-' + span + ' min-w-0">' + html + "</div>").join("") + "</div>";
    host.innerHTML =
      (note ? notice(note) : "") +
      statusStrip(d) +
      tiles(d) +
      grid([[8, activityCard(d)], [4, attentionCard(d)]]) +
      grid([[4, outcomesCard(d)], [4, languagesCard(d)], [4, hoursCard(d)]]) +
      grid([[8, recentCard(d.recent_calls)], [4, '<div class="flex flex-col gap-6">' + goalsCard(d.goals) + spendCard(d) + "</div>"]]) +
      '<div class="mb-6">' + agentsCard(roster, d.agents) + "</div>";
    renderChart(d.timeseries.buckets || []);
    watchResize(d.timeseries.buckets || []);
    bind("ov_att_more", "click", (evt) => {
      host.querySelectorAll(".ov-att-more").forEach((el) => el.classList.remove("hidden"));
      evt.currentTarget.remove();
    });
  };

  function bindHeader() {
    document.querySelectorAll(".range-btn").forEach((b) => b.addEventListener("click", () => {
      curRange = b.dataset.range;
      localStorage.setItem("vo_ov_range", curRange);
      views.overview();
    }));
    const panel = document.getElementById("ov_help_panel");
    const toggle = (open) => {
      if (!panel) return;
      panel.classList.toggle("hidden", !open);
      const btn = document.getElementById("ov_help");
      if (btn) btn.setAttribute("aria-expanded", String(open));
      localStorage.setItem("vo_ov_help", open ? "1" : "0");
    };
    bind("ov_help", "click", () => toggle(panel.classList.contains("hidden")));
    bind("ov_help_close", "click", () => toggle(false));
    if (localStorage.getItem("vo_ov_help") === "1") toggle(true);
  }
})();

/* ---- Agents (AI Agent control center) ----------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, fmtDur, fmtDate, icon, metric } = V;

  const STATUS = {
    active: { label: "● Active", cls: "bg-secondary-container/50 text-secondary" },
    needs_attention: { label: "⚠ Needs attention", cls: "bg-[#b45309]/10 text-[#b45309]" },
    ready: { label: "✓ Ready", cls: "bg-primary-container/10 text-primary-container" },
    draft: { label: "○ Draft", cls: "bg-surface-container text-on-surface-variant" },
    paused: { label: "⏸ Paused", cls: "bg-surface-container text-on-surface-variant" },
  };
  const OUTCOME_ICON = {
    "Completed": ["✓", "text-secondary"], "Human Transfer": ["↗", "text-[#b45309]"],
    "Partial": ["⚠", "text-[#b45309]"], "Failed": ["✕", "text-error"], "Callback not saved": ["☏", "text-error"],
    "Abandoned": ["☎", "text-on-surface-variant"], "In Progress": ["•", "text-on-surface-variant"],
  };
  const AGENT_TEMPLATES = [
    ["Customer Reception", "Handles incoming calls, FAQs, and routing.", "Receptionist"],
    ["Appointment Booking", "Books, reschedules, and confirms appointments.", "Appointment Booker"],
    ["Customer Support", "Answers questions and creates support tickets.", "Support Agent"],
    ["Lead Qualification", "Qualifies inbound leads and captures details.", "Lead Qualifier"],
    ["Order Support", "Handles order status and changes.", "Order Support"],
    ["Custom", "Start from scratch and configure everything yourself.", ""],
  ];
  const money = (v) => (v == null ? "--" : "₹" + v);
  const rate = (v, calls) => (calls ? v + "%" : "--");
  function statusBadge(s) {
    const x = STATUS[s] || STATUS.draft;
    return '<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium ' +
      x.cls + '">' + esc(x.label) + "</span>";
  }
  function healthPill(score, calls) {
    if (!calls) return '<span class="text-on-surface-variant text-sm">-- health</span>';
    const cls = score >= 80 ? "text-secondary" : (score >= 70 ? "text-[#b45309]" : "text-error");
    const word = score >= 80 ? "Healthy" : (score >= 70 ? "Fair" : "At risk");
    return '<span class="' + cls + ' text-sm font-medium">' + score + "/100 · " + word + "</span>";
  }
  const langLine = (langs) => (langs && langs.length ? langs.join(" · ") : "No calls yet");

  /* ---------- List page ---------- */
  let _cache = [];

  views.agents = async function (params) {
    if (params && params[0]) return agentDetail(params[0], params[1]);
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">AI Agents</h1>' +
      '<p class="text-on-surface-variant mt-1">Create, manage, and improve your AI voice workforce.</p></div>' +
      '<div class="flex gap-2">' +
      (window.__vo.can.manageAgents()
        ? '<button id="tpl" class="' + C.ghost + '">' + icon("dashboard_customize", 18) + "Create from Template</button>" +
          '<button id="new" class="' + C.btn + '">' + icon("add", 18) + "New Agent</button>"
        : "") + "</div></div>";
    app().innerHTML = layout("agents", header + '<div id="ag" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", newAgentModal);
    bind("tpl", "click", newAgentModal);

    let data;
    try { data = await api("/v1/analytics/agents?range=30d"); }
    catch (e) { document.getElementById("ag").textContent = e.message; return; }
    _cache = data.agents || [];

    const s = data.summary;
    const tile = (big, label, dot) =>
      '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl px-5 py-3 flex items-center gap-3 shadow-sm">' +
      (dot ? '<span class="shrink-0">' + dot + "</span>" : "") +
      '<div><span class="text-xl font-bold text-on-surface">' + big + "</span>" +
      ' <span class="text-sm text-on-surface-variant">' + esc(label) + "</span></div></div>";
    const dotSpan = (color) => '<span style="width:8px;height:8px;border-radius:9999px;background:' + color + ';display:inline-block"></span>';
    const summaryLine =
      '<div class="flex flex-wrap gap-3 mb-6">' +
      tile(s.total, "Total agents") +
      tile(s.active, "Active", dotSpan("#006a61")) +
      tile(s.draft + s.ready, "Draft / Ready", dotSpan("#c7c4d8")) +
      tile(s.needs_attention, "Needs attention", '<span class="text-[#b45309] material-symbols-outlined" style="font-size:15px;line-height:1">warning_amber</span>') +
      "</div>";

    // Custom dropdown state (replaces native <select>).
    let curStatus = "all";
    let curSort = "health";

    const DD_STATUS = [
      ["all", "All statuses", null],
      ["active", "Active", "text-secondary"],
      ["needs_attention", "Needs attention", "text-[#b45309]"],
      ["ready", "Ready", "text-primary-container"],
      ["draft", "Draft", "text-on-surface-variant"],
      ["paused", "Paused", "text-on-surface-variant"],
    ];
    const DD_SORT = [
      ["health", "Health score"],
      ["calls", "Most calls"],
      ["name", "Name A–Z"],
    ];


    function ddBtn(id, label) {
      return '<button type="button" id="' + id + '" class="vo-dd-trigger inline-flex items-center gap-1.5 bg-surface-container-lowest border border-outline-variant/40 px-3.5 py-2 rounded-xl text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors">' +
        '<span id="' + id + '_lbl">' + esc(label) + '</span>' + icon("expand_more", 15) + '</button>';
    }
    function ddPanel(id, items) {
      return '<div class="vo-dd-panel" id="' + id + '_panel">' +
        items.map(([val, label, cls]) =>
          '<button type="button" data-val="' + esc(val) + '" class="vo-dd-item dd-item">' +
          (cls ? '<span style="width:7px;height:7px;border-radius:9999px;background:currentColor;opacity:.7;flex-shrink:0"></span>' : '<span style="width:7px"></span>') +
          esc(label) + '</button>').join("") + '</div>';
    }

    const controls =
      '<div class="flex flex-wrap items-center gap-2.5 mb-5">' +
      '<div class="relative flex-1 min-w-[200px] max-w-sm">' +
      '<span class="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/60 pointer-events-none">' + icon("search", 16) + "</span>" +
      '<input id="q" class="' + C.input + ' pl-9" placeholder="Search agents…"/></div>' +
      '<div class="vo-dd">' + ddBtn("dd_status", "All statuses") + ddPanel("dd_status_panel", DD_STATUS) + "</div>" +
      '<div class="vo-dd">' + ddBtn("dd_sort", "Sort: Health") + ddPanel("dd_sort_panel", DD_SORT.map(([v, l]) => [v, l, null])) + "</div>" +
      '<div class="ml-auto inline-flex items-center bg-surface-container rounded-xl p-1 gap-0.5">' +
      '<button id="vcards" class="view-btn px-3.5 py-1.5 rounded-lg text-sm font-medium bg-surface-container-lowest text-on-surface shadow-sm transition-all">Cards</button>' +
      '<button id="vtable" class="view-btn px-3.5 py-1.5 rounded-lg text-sm text-on-surface-variant hover:text-on-surface transition-all">Table</button></div></div>';

    document.getElementById("ag").innerHTML = summaryLine + controls + '<div id="agrid"></div>';

    // Bind search.
    bind("q", "input", renderList);

    // Bind custom dropdowns (CSS :focus-within opens panel; mousedown picks item before blur).
    function bindDD(btnId, panelId, items, onPick) {
      const panel = document.getElementById(panelId);
      if (!panel) return;
      panel.querySelectorAll(".dd-item").forEach((item) => item.addEventListener("mousedown", (e) => {
        e.preventDefault();
        onPick(item.dataset.val);
        const picked = items.find(([v]) => v === item.dataset.val);
        if (picked) document.getElementById(btnId + "_lbl").textContent = picked[1];
        setTimeout(() => { if (document.activeElement) document.activeElement.blur(); }, 10);
        renderList();
      }));
    }

    // Override renderList to use curStatus/curSort instead of DOM select values.
    bindDD("dd_status", "dd_status", DD_STATUS, (v) => { curStatus = v; });
    bindDD("dd_sort", "dd_sort", DD_SORT, (v) => { curSort = v; });
    window.__agStatus = () => curStatus;
    window.__agSort = () => curSort;

    let view = "cards";
    bind("vcards", "click", () => { view = "cards"; toggleView(view); renderList(); });
    bind("vtable", "click", () => { view = "table"; toggleView(view); renderList(); });
    window.__agview = () => view;
    renderList();
  };

  function toggleView(view) {
    document.getElementById("vcards").className = "view-btn px-3.5 py-1.5 rounded-lg text-sm font-medium transition-all " + (view === "cards" ? "bg-surface-container-lowest text-on-surface shadow-sm" : "text-on-surface-variant hover:text-on-surface");
    document.getElementById("vtable").className = "view-btn px-3.5 py-1.5 rounded-lg text-sm font-medium transition-all " + (view === "table" ? "bg-surface-container-lowest text-on-surface shadow-sm" : "text-on-surface-variant hover:text-on-surface");
  }
  function renderList() {
    const q = (document.getElementById("q").value || "").toLowerCase();
    const fs = window.__agStatus ? window.__agStatus() : "all";
    const sort = window.__agSort ? window.__agSort() : "health";
    let list = _cache.filter((a) =>
      (!q || a.name.toLowerCase().includes(q) || (a.description || "").toLowerCase().includes(q)) &&
      (fs === "all" || a.status === fs));
    list.sort((a, b) => sort === "name" ? a.name.localeCompare(b.name) :
      sort === "calls" ? b.calls - a.calls : b.health_score - a.health_score);

    const grid = document.getElementById("agrid");
    if (!list.length) {
      const filtered = _cache.length > 0;
      grid.innerHTML = '<div class="' + C.card + ' text-center py-16 max-w-lg mx-auto">' +
        '<div class="text-primary-container mb-3">' + icon("smart_toy", 44) + "</div>" +
        '<div class="text-lg font-medium">' + (filtered ? "No agents match your filters" : "Create your first AI agent") + "</div>" +
        '<p class="text-sm text-on-surface-variant mt-1 mb-5">' +
        (filtered ? "Try clearing your search or status filter." : "Start with a template or build one from scratch.") + "</p>" +
        (filtered || !window.__vo.can.manageAgents() ? "" : '<button id="empty_new" class="' + C.btn + ' mx-auto">' + icon("add", 18) + "Create Agent</button>") + "</div>";
      bind("empty_new", "click", newAgentModal);
      return;
    }
    if ((window.__agview && window.__agview()) === "table") { grid.innerHTML = tableView(list); return; }
    grid.innerHTML = '<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-5 auto-rows-fr">' + list.map(card).join("") + "</div>";
    bindKebabs();
  }

  function bindKebabs() {
    const closeAll = () => document.querySelectorAll(".kmenu").forEach((m) => m.classList.add("hidden"));
    document.querySelectorAll(".kebab").forEach((b) => b.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const menu = b.nextElementSibling;
      const wasHidden = menu.classList.contains("hidden");
      closeAll();
      if (wasHidden) menu.classList.remove("hidden");
    }));
    document.querySelectorAll(".kmenu-act").forEach((b) => b.addEventListener("click", async (e) => {
      e.preventDefault();
      const status = b.dataset.act === "pause" ? "paused" : "active";
      try { await api("/v1/agents/" + b.dataset.id, { method: "PATCH", body: { status } }); toast("Agent " + status); views.agents(); }
      catch (err) { toast(err.message, "error"); }
    }));
    if (!window.__kebabDoc) {
      window.__kebabDoc = true;
      document.addEventListener("click", () => document.querySelectorAll(".kmenu").forEach((m) => m.classList.add("hidden")));
    }
  }

  const _open = (id) => "#/agents/" + esc(id);
  const outBtn = "inline-flex items-center gap-1 text-sm font-medium text-primary-container hover:text-primary transition-colors";

  function stat(v, label) {
    return '<div class="flex flex-col gap-0.5">' +
      '<div class="text-base font-bold text-on-surface tabular-nums">' + esc(v) + "</div>" +
      '<div class="text-[11px] text-on-surface-variant/70 leading-tight">' + esc(label) + "</div></div>";
  }

  function kebab(a) {
    const extra = a.raw_status === "active"
      ? '<button data-act="pause" data-id="' + a.agent_id + '" class="kmenu-act block w-full text-left px-3 py-1.5 hover:bg-surface-container text-sm">Pause</button>'
      : (a.raw_status === "paused"
        ? '<button data-act="resume" data-id="' + a.agent_id + '" class="kmenu-act block w-full text-left px-3 py-1.5 hover:bg-surface-container text-sm">Resume</button>' : "");
    return '<div class="relative">' +
      '<button class="kebab p-1.5 rounded-lg hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface-variant transition-colors">' + icon("more_vert", 16) + "</button>" +
      '<div class="kmenu hidden absolute right-0 mt-1 w-44 bg-surface-container-lowest border border-outline-variant/40 rounded-2xl shadow-lg z-20 py-1.5 text-sm overflow-hidden">' +
      '<a href="' + _open(a.agent_id) + '" class="block px-4 py-2 hover:bg-surface-container text-on-surface">Open agent</a>' +
      '<a href="' + _open(a.agent_id) + '/configure" class="block px-4 py-2 hover:bg-surface-container text-on-surface">Edit</a>' +
      extra + "</div></div>";
  }

  function infoPanel(kind, title, body) {
    const style = kind === "amber"
      ? "bg-[#b45309]/[0.06] border border-[#b45309]/20 rounded-xl"
      : "bg-surface-container/60 border border-outline-variant/30 rounded-xl";
    const ic = kind === "amber"
      ? '<span class="text-[#b45309] shrink-0 material-symbols-outlined text-[16px]">warning</span>'
      : '<span class="text-primary-container shrink-0 material-symbols-outlined text-[16px]">checklist</span>';
    return '<div class="' + style + ' px-3.5 py-3 flex items-start gap-2.5">' + ic +
      '<div><div class="text-sm font-medium text-on-surface">' + esc(title) + "</div>" +
      (body ? '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(body) + "</div>" : "") + "</div></div>";
  }

  function healthText(score) {
    const color = score >= 80 ? "#006a61" : (score >= 70 ? "#b45309" : "#ba1a1a");
    return '<span class="inline-flex items-center gap-1.5 text-sm font-semibold">'
      + '<span style="width:7px;height:7px;border-radius:9999px;background:' + color + '"></span>'
      + '<span style="color:' + color + '">' + score + "</span></span>";
  }

  function card(a) {
    const id = a.agent_id;
    const head =
      '<div class="flex items-start justify-between gap-2 mb-5">' +
      '<div class="min-w-0 flex-1">' +
      '<a href="' + _open(id) + '" class="font-semibold text-[15px] text-on-surface hover:text-primary-container transition-colors">' + esc(a.name) + "</a>" +
      '<p class="text-[13px] text-on-surface-variant mt-0.5 line-clamp-2 leading-snug">' + esc(a.description || "No description yet") + "</p></div>" +
      '<div class="flex items-center gap-1 shrink-0 ml-2">' + statusBadge(a.status) + kebab(a) + "</div></div>";

    let body;
    if (a.status === "draft") {
      body = infoPanel("blue", "Setup incomplete", a.readiness.completed + " of " + a.readiness.total + " steps completed") +
        '<div class="mt-auto pt-4"><a href="' + _open(id) + '" class="' + C.btn + ' w-full justify-center">Continue setup</a></div>';
    } else if (a.status === "ready") {
      body = infoPanel("blue", "Ready to deploy", "All setup steps complete") +
        '<div class="mt-auto pt-4"><a href="' + _open(id) + '" class="' + C.btn + ' w-full justify-center">Deploy</a></div>';
    } else if (a.calls === 0) {
      body = infoPanel(a.status === "needs_attention" ? "amber" : "blue", "No calls yet",
        "Your activity will appear here once it handles its first call.") +
        '<div class="flex justify-end mt-auto pt-4"><a href="' + _open(id) + '" class="' + outBtn + '">Open Agent <span class="opacity-60">→</span></a></div>';
    } else {
      const metrics =
        '<div class="grid grid-cols-4 gap-3 mb-1">' +
        stat(a.calls, "Calls") + stat(rate(a.goal_success_rate, a.calls), "Goal success") +
        stat(rate(a.containment_rate, a.calls), "AI containment") + stat(money(a.cost_per_minute), "Cost/min") +
        "</div>";
      const lang = a.languages && a.languages.length
        ? '<span class="inline-flex items-center gap-1.5 text-on-surface-variant">' +
          '<span class="material-symbols-outlined text-[14px] text-on-surface-variant/60">language</span>' +
          '<span class="text-[12px]">' + esc(a.languages.join(" · ")) + "</span></span>" : "<span></span>";
      const phone = a.phone_number
        ? '<span class="inline-flex items-center gap-1.5 text-on-surface-variant">' +
          '<span class="material-symbols-outlined text-[14px] text-on-surface-variant/60">call</span>' +
          '<span class="text-[12px]">' + esc(a.phone_number) + "</span></span>" : "";
      const langRow = (a.languages && a.languages.length) || a.phone_number
        ? '<div class="flex items-center justify-between py-3 my-3 border-t border-b border-outline-variant/20">' + lang + phone + "</div>"
        : '<div class="my-3"></div>';
      const reason = a.status === "needs_attention" && a.attention_reason
        ? '<div class="text-[12px] text-[#b45309] mb-3 flex items-center gap-1.5">' +
          '<span class="material-symbols-outlined text-[14px]">warning_amber</span>' +
          esc(a.attention_reason) + "</div>" : "";
      body = metrics + langRow + reason +
        '<div class="flex items-center justify-between mt-auto">' + healthText(a.health_score) +
        '<a href="' + _open(id) + '" class="' + outBtn + '">Open Agent <span class="opacity-60">→</span></a></div>';
    }
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-5 shadow-sm flex flex-col h-full hover:shadow-md hover:border-outline-variant/50 transition-all">' + head + body + "</div>";
  }
  function initials(name) {
    return (name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase();
  }
  function avatar(name) {
    return '<span class="w-9 h-9 rounded-full bg-primary-container/10 text-primary-container flex items-center justify-center text-xs font-semibold shrink-0">' +
      esc(initials(name)) + "</span>";
  }
  function healthCell(a) {
    if (!a.calls) return '<span class="text-on-surface-variant">--</span>';
    const s = a.health_score;
    const color = s >= 80 ? "#006a61" : (s >= 70 ? "#b45309" : "#ba1a1a");
    return '<div class="flex items-center gap-2"><div style="width:56px;height:6px;border-radius:9999px;background:#e5eeff">' +
      '<div style="width:' + s + '%;height:6px;border-radius:9999px;background:' + color + '"></div></div>' +
      '<span class="text-sm font-medium">' + s + "</span></div>";
  }
  function tcell(v, calls) {
    // Muted em-dash when a metric isn't meaningful yet (no calls / no data).
    if (v == null || v === "--") return '<td class="px-4 py-3 text-sm text-on-surface-variant">--</td>';
    return '<td class="px-4 py-3 text-sm ' + (calls ? "" : "text-on-surface-variant") + '">' + esc(v) + "</td>";
  }

  function tableView(list) {
    const rows = list.map((a) =>
      '<tr class="border-b border-outline-variant/20 hover:bg-surface-container/40 transition-colors">' +
      '<td class="px-4 py-3"><div class="flex items-center gap-3">' + avatar(a.name) +
      '<div class="min-w-0"><a class="font-medium hover:text-primary-container" href="#/agents/' + esc(a.agent_id) + '">' + esc(a.name) + "</a>" +
      '<div class="text-xs text-on-surface-variant truncate max-w-[280px]">' + esc(a.description || "No description yet") + "</div></div></div></td>" +
      '<td class="px-4 py-3">' + statusBadge(a.status) + "</td>" +
      tcell(a.calls, true) +
      tcell(a.calls ? a.goal_success_rate + "%" : null, a.calls) +
      tcell(a.calls ? a.containment_rate + "%" : null, a.calls) +
      tcell(a.cost_per_minute == null ? null : "₹" + a.cost_per_minute, a.calls) +
      '<td class="px-4 py-3">' + healthCell(a) + "</td>" +
      '<td class="px-4 py-3 text-right"><a href="#/agents/' + esc(a.agent_id) + '" class="' + outBtn + '">Open →</a></td>' +
      "</tr>"
    ).join("");
    const th = (h, extra) => '<th class="px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-on-surface-variant ' + (extra || "text-left") + '">' + h + "</th>";
    return '<div class="' + C.card + ' p-0 overflow-hidden"><div class="overflow-x-auto"><table class="w-full">' +
      '<thead><tr class="border-b border-outline-variant/40 bg-surface-container/30">' +
      th("Agent") + th("Status") + th("Calls") + th("Goal") + th("Containment") + th("Cost/min") + th("Health") + th("", "text-right") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>" +
      '<div class="px-4 py-3 text-xs text-on-surface-variant border-t border-outline-variant/20">' + list.length + " agent" + (list.length === 1 ? "" : "s") + "</div></div>";
  }

  /* ---------- New Agent (guided template flow) ---------- */
  function newAgentModal() {
    const cards = AGENT_TEMPLATES.map(([title, desc, name], i) =>
      '<button data-i="' + i + '" class="tpl-pick text-left ' + C.card + ' hover:ring-1 hover:ring-primary-container">' +
      '<div class="font-medium">' + esc(title) + "</div>" +
      '<p class="text-sm text-on-surface-variant mt-1">' + esc(desc) + "</p></button>").join("");
    modal("Create your AI Agent", "What would you like your agent to do?",
      '<div class="grid md:grid-cols-2 gap-3">' + cards + "</div>" +
      '<div id="tpl_form" class="hidden mt-4 pt-4 border-t border-outline-variant/30">' +
      '<div class="grid md:grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Agent name</label><input id="na_name" class="' + C.input + '"/></div>' +
      '<div><label class="' + C.label + '">Purpose</label><input id="na_desc" class="' + C.input + '" placeholder="What this agent does"/></div>' +
      '</div><div class="mt-3 flex gap-2"><button id="na_create" class="' + C.btn + '">Create agent</button></div></div>');
    document.querySelectorAll(".tpl-pick").forEach((b) => b.addEventListener("click", () => {
      const [title, desc, name] = AGENT_TEMPLATES[b.dataset.i];
      document.getElementById("tpl_form").classList.remove("hidden");
      document.getElementById("na_name").value = name;
      document.getElementById("na_desc").value = name ? desc : "";
      document.querySelectorAll(".tpl-pick").forEach((x) => x.classList.remove("ring-1", "ring-primary-container"));
      b.classList.add("ring-1", "ring-primary-container");
      document.getElementById("na_name").focus();
    }));
    bind("na_create", "click", async () => {
      const name = document.getElementById("na_name").value.trim();
      if (!name) return toast("Give your agent a name", "error");
      try {
        const a = await api("/v1/agents", { method: "POST", body: { name, description: document.getElementById("na_desc").value.trim() || null } });
        closeModal(); toast("Agent created -- let's set it up");
        location.hash = "#/agents/" + a.id;
      } catch (e) { toast(e.message, "error"); }
    });
  }

  /* ---------- Agent detail (control center) ---------- */
  const TABS = ["overview", "configure", "goals", "knowledge", "tools", "calls", "analytics"];
  // "goals" keeps its route (bookmarks, links) but reads as what it is: the jobs this agent does.
  const TAB_LABELS = { goals: "Jobs" };

  async function agentDetail(id, tab) {
    tab = TABS.includes(tab) ? tab : "overview";
    app().innerHTML = layout("agents",
      '<a href="#/agents" class="inline-flex items-center gap-1 text-sm text-on-surface-variant hover:text-on-surface mb-4">' +
      icon("arrow_back", 16) + "All Agents</a>" +
      '<div id="d" class="text-on-surface-variant">Loading…</div>');
    let d;
    try { d = await api("/v1/analytics/agents/" + id); }
    catch (e) { document.getElementById("d").textContent = e.message; return; }

    const actions = headerActions(d);
    const langBadge = d.languages && d.languages.length
      ? '<span class="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-surface-container text-on-surface-variant">' +
        '<span class="material-symbols-outlined text-[13px]">language</span>' + esc(d.languages.join(" · ")) + "</span>" : "";
    const phoneBadge = d.phone_number
      ? '<span class="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-surface-container text-on-surface-variant">' +
        '<span class="material-symbols-outlined text-[13px]">call</span>' + esc(d.phone_number) + "</span>" : "";

    const tabsBar = '<div class="flex gap-0 border-b border-outline-variant/25 mt-6 mb-0 overflow-x-auto">' +
      TABS.map((t) => '<a href="#/agents/' + esc(id) + "/" + t +
        '" class="px-5 py-3 text-[13px] font-medium capitalize whitespace-nowrap transition-colors ' +
        (t === tab
          ? "border-b-2 border-primary-container text-primary-container"
          : "text-on-surface-variant hover:text-on-surface border-b-2 border-transparent") + '">' +
        (TAB_LABELS[t] || t.charAt(0).toUpperCase() + t.slice(1)) + "</a>").join("") + "</div>";

    document.getElementById("d").innerHTML =
      '<div class="flex items-start justify-between gap-6 px-6 py-5 bg-surface-container-lowest rounded-2xl border border-outline-variant/30 shadow-sm">' +
      '<div class="min-w-0">' +
      '<div class="flex items-center gap-3 mb-1.5"><h1 class="text-xl font-semibold tracking-tight text-on-surface">' + esc(d.name) + "</h1>" +
      statusBadge(d.status) + "</div>" +
      '<div class="text-[13px] text-on-surface-variant mb-3">' + esc(d.description || "No description yet") + "</div>" +
      '<div class="flex flex-wrap items-center gap-2">' + langBadge + phoneBadge + "</div></div>" +
      '<div class="flex items-center gap-2 shrink-0">' + actions + "</div></div>" +
      tabsBar +
      '<div id="tabc" class="pt-7"></div>';

    bindHeaderActions(d);
    renderTab(d, tab);
  }

  function headerActions(d) {
    const testBtn = '<button id="a_test" class="' + C.ghost + '">' + icon("mic", 16) + "Test</button>";
    if (d.status === "draft") return '<button id="a_setup" class="' + C.btn + '">Complete Setup</button>' + testBtn;
    if (d.status === "ready") return '<button id="a_deploy" class="' + C.btn + '">' + icon("rocket_launch", 16) + "Deploy</button>" + testBtn;
    const pauseBtn = d.raw_status === "paused"
      ? '<button id="a_resume" class="' + C.btn + '">Resume</button>'
      : '<button id="a_pause" class="' + C.ghost + '">Pause</button>';
    return testBtn + '<a href="#/agents/' + esc(d.agent_id) + '/configure" class="' + C.ghost + '">Edit</a>' + pauseBtn;
  }
  function bindHeaderActions(d) {
    bind("a_test", "click", () => testModal(d));
    bind("a_setup", "click", () => { location.hash = "#/agents/" + d.agent_id + "/overview"; });
    bind("a_deploy", "click", () => deployPanel(d));
    bind("a_pause", "click", async () => { await setStatus(d.agent_id, "paused"); });
    bind("a_resume", "click", async () => { await setStatus(d.agent_id, "active"); });
  }
  async function setStatus(id, status) {
    try { await api("/v1/agents/" + id, { method: "PATCH", body: { status } }); toast("Agent " + status); agentDetail(id, "overview"); }
    catch (e) { toast(e.message, "error"); }
  }

  function renderTab(d, tab) {
    const c = document.getElementById("tabc");
    if (tab === "overview") return renderOverviewTab(d, c);
    if (tab === "configure") return renderConfigureTab(d, c);
    if (tab === "goals") return renderGoalsTab(d, c);
    if (tab === "knowledge") return renderAgentKnowledgeTab(d, c);
    if (tab === "tools") return renderLinkTab(c, "Tools", "build", "Give this agent actions: calendar, call transfer, webhooks and more.", "#/tools");
    if (tab === "calls") return renderCallsTab(d, c);
    if (tab === "analytics") return renderAnalyticsTab(d, c);
  }

  // ---- Readiness ------------------------------------------------------------
  function readinessPanel(d) {
    const r = d.readiness;
    const done = r.completed >= r.total;
    const pct = Math.round((r.completed / r.total) * 100);

    // Split items into done/pending for cleaner scan
    const itemRow = (i) =>
      '<div class="flex items-center gap-3 py-2.5 border-b border-outline-variant/10 last:border-0">' +
      '<div class="w-6 h-6 rounded-full flex items-center justify-center shrink-0 ' +
      (i.done ? "bg-secondary/10" : "bg-surface-container") + '">' +
      '<span class="material-symbols-outlined text-[14px] ' + (i.done ? "text-secondary" : "text-on-surface-variant/40") + '">' +
      (i.done ? "check" : "radio_button_unchecked") + "</span></div>" +
      '<span class="text-sm ' + (i.done ? "text-on-surface" : "text-on-surface-variant") + '">' + esc(i.label) + "</span>" +
      (!i.done ? '<span class="ml-auto text-xs text-primary-container font-medium">Required</span>' : "") +
      "</div>";

    const nextIncomplete = r.items.find((i) => !i.done);
    const nextAction = nextIncomplete ? ({
      "business": { label: "Add a description", href: "#/agents/" + d.agent_id + "/configure" },
      "goals": { label: "Add a goal", href: "#/agents/" + d.agent_id + "/goals" },
      "knowledge": { label: "Connect knowledge", href: "#/knowledge" },
      "tools": { label: "Connect tools", href: "#/tools" },
      "phone": { label: "Assign a number", href: "#/numbers" },
      "test": { label: "Make a test call", href: "#/agents/" + d.agent_id + "/configure" },
    }[nextIncomplete.key] || null) : null;

    return (
      '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl shadow-sm mb-7 overflow-hidden">' +
      '<div class="px-6 py-5 border-b border-outline-variant/15 flex items-start justify-between gap-4">' +
      '<div>' +
      '<div class="font-semibold text-on-surface mb-0.5">' + (done ? "Ready to deploy" : "Finish setting up this agent") + "</div>" +
      '<p class="text-[13px] text-on-surface-variant">' +
      (done ? "All setup steps are complete. Deploy when ready." : (r.total - r.completed) + " step" + (r.total - r.completed === 1 ? "" : "s") + " left before this agent can handle calls.") +
      "</p></div>" +
      '<div class="text-right shrink-0">' +
      '<div class="text-2xl font-bold text-on-surface tabular-nums">' + r.completed + '<span class="text-base font-normal text-on-surface-variant">/' + r.total + "</span></div>" +
      '<div class="text-[11px] text-on-surface-variant/60 mt-0.5">steps complete</div></div>' +
      "</div>" +
      '<div style="height:3px;background:#e5eeff"><div style="width:' + pct + '%;height:3px;background:' + (done ? "#006a61" : "#4f46e5") + ';transition:width .4s"></div></div>' +
      '<div class="px-6 py-2">' + r.items.map(itemRow).join("") + "</div>" +
      '<div class="px-6 py-4 bg-surface-container/30 border-t border-outline-variant/10 flex items-center justify-between gap-4">' +
      (r.ready
        ? '<span class="text-sm text-secondary flex items-center gap-1.5"><span class="material-symbols-outlined text-[16px]">check_circle</span>Ready to deploy</span>'
        : '<span class="text-[13px] text-on-surface-variant">Complete all steps above to enable deployment.</span>') +
      (r.ready
        ? '<button id="rp_deploy" class="' + C.btn + ' gap-2"><span class="material-symbols-outlined text-[16px]">rocket_launch</span>Deploy Agent</button>'
        : (nextAction
            ? '<a href="' + nextAction.href + '" class="' + C.btn + '">' + nextAction.label + '</a>'
            : "")) +
      "</div></div>"
    );
  }

  // ---- 3 Performance signals ------------------------------------------------
  // Deliberately NOT 8 metrics. Three questions the user actually asks:
  // "Is it completing goals?", "Is it staying contained?", "Is the cost OK?"
  function signalCards(p) {
    const na = p.calls === 0;

    function signal(label, value, sublabel, state) {
      // state: "good" | "warn" | "bad" | "na"
      const colors = {
        good: { ring: "border-secondary/30", bg: "bg-secondary/[0.04]", text: "text-secondary", dot: "#006a61" },
        warn: { ring: "border-[#b45309]/30", bg: "bg-[#b45309]/[0.04]", text: "text-[#b45309]", dot: "#b45309" },
        bad:  { ring: "border-error/30",     bg: "bg-error/[0.04]",     text: "text-error",     dot: "#ba1a1a" },
        na:   { ring: "border-outline-variant/30", bg: "", text: "text-on-surface-variant", dot: "#c7c4d8" },
      };
      const c = colors[state] || colors.na;
      return '<div class="bg-surface-container-lowest border ' + c.ring + ' rounded-2xl p-5 shadow-sm flex flex-col gap-2.5">' +
        '<div class="flex items-center justify-between">' +
        '<span class="text-[11px] font-semibold uppercase tracking-widest text-on-surface-variant/60">' + esc(label) + "</span>" +
        (state !== "na" ? '<span style="width:8px;height:8px;border-radius:9999px;background:' + c.dot + '"></span>' : "") +
        "</div>" +
        '<div class="text-[2.25rem] font-bold leading-none tracking-tight ' + (na ? "text-on-surface-variant/30" : "text-on-surface") + '">' +
        esc(value) + "</div>" +
        '<div class="text-[12px] ' + c.text + '">' + esc(sublabel) + "</div>" +
        "</div>";
    }

    const gc = p.goal_completion_rate;
    const ct = p.containment_rate;
    const cpm = p.cost_per_minute;

    const gcState = na ? "na" : gc >= 80 ? "good" : gc >= 60 ? "warn" : "bad";
    const gcSub   = na ? "No calls yet" : gc >= 80 ? "Goals completing well" : gc >= 60 ? "Some goals failing" : "Most goals not completing";

    const ctState = na ? "na" : ct >= 70 ? "good" : ct >= 50 ? "warn" : "bad";
    const ctSub   = na ? "No calls yet" : ct >= 70 ? "Handling calls without transfers" : ct >= 50 ? "Frequent human transfers" : "Most calls escalating";

    const budget = 4.0;
    const cpmState = na || cpm == null ? "na" : cpm <= budget ? "good" : cpm <= budget * 1.25 ? "warn" : "bad";
    const cpmSub   = na || cpm == null ? "No calls yet" : cpm <= budget ? "Below ₹" + budget + " budget" : cpm <= budget * 1.25 ? "Near budget limit" : "Over ₹" + budget + " budget";

    return '<div class="grid grid-cols-1 md:grid-cols-3 gap-4 mb-7">' +
      signal("Goal completion", na ? "—" : gc + "%", gcSub, gcState) +
      signal("AI containment", na ? "—" : ct + "%", ctSub, ctState) +
      signal("Cost / minute", na || cpm == null ? "—" : "₹" + cpm, cpmSub, cpmState) +
      "</div>";
  }

  // ---- Issues ---------------------------------------------------------------
  function issuesPanel(issues) {
    if (!issues || !issues.length) return "";
    const items = issues.map((a) => {
      const sev = a.severity === "high";
      return '<div class="flex items-start justify-between gap-4 py-3.5 border-b border-outline-variant/15 last:border-0">' +
        '<div class="flex items-start gap-3">' +
        '<div class="w-7 h-7 rounded-lg flex items-center justify-center shrink-0 mt-0.5 ' + (sev ? "bg-error/10" : "bg-[#b45309]/10") + '">' +
        '<span class="material-symbols-outlined text-[15px] ' + (sev ? "text-error" : "text-[#b45309]") + '">warning</span></div>' +
        '<div><div class="text-sm font-medium text-on-surface">' + esc(a.title) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(a.detail) + "</div></div></div>" +
        '<a href="' + esc(a.action.href) + '" class="shrink-0 text-xs font-medium text-primary-container hover:underline px-3 py-1.5 rounded-xl border border-primary-container/25 hover:bg-primary-container/5 transition-colors whitespace-nowrap">' + esc(a.action.label) + "</a></div>";
    }).join("");
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm mb-7">' +
      '<div class="flex items-center gap-2 mb-1">' +
      '<span class="material-symbols-outlined text-[#b45309] text-[18px]">warning_amber</span>' +
      '<span class="font-semibold text-on-surface">Needs Attention</span></div>' +
      '<p class="text-xs text-on-surface-variant mb-4">Review the items below to keep this agent performing well.</p>' +
      items + "</div>";
  }

  // ---- Goals ----------------------------------------------------------------
  function goalPerfList(goals) {
    if (!goals || !goals.length) {
      return '<div class="text-center py-10">' +
        '<div class="text-on-surface-variant/40 mb-2"><span class="material-symbols-outlined text-[32px]">flag</span></div>' +
        '<div class="text-sm font-medium text-on-surface-variant">No goal outcomes yet</div>' +
        '<p class="text-xs text-on-surface-variant/60 mt-1">Goal results will appear once calls are handled.</p></div>';
    }
    return goals.map((g) => {
      const pct = g.completion_rate;
      const color = pct >= 80 ? "#006a61" : (pct >= 50 ? "#b45309" : "#ba1a1a");
      const label = pct >= 80 ? "text-secondary" : (pct >= 50 ? "text-[#b45309]" : "text-error");
      return '<div class="py-4 border-b border-outline-variant/15 last:border-0">' +
        '<div class="flex items-center justify-between mb-2">' +
        '<span class="text-sm font-medium text-on-surface">' + esc(g.name) + "</span>" +
        '<span class="text-sm font-bold tabular-nums ' + label + '">' + pct + "%</span></div>" +
        '<div class="flex items-center gap-3">' +
        '<div class="flex-1" style="height:5px;border-radius:9999px;background:#e5eeff">' +
        '<div style="width:' + pct + '%;height:5px;border-radius:9999px;background:' + color + ';transition:width .3s"></div></div>' +
        '<span class="text-xs text-on-surface-variant/60 tabular-nums shrink-0">' + g.completed + "/" + g.total + "</span></div></div>";
    }).join("");
  }

  // ---- Recent calls ---------------------------------------------------------
  function recentCallsTable(calls) {
    if (!calls || !calls.length) {
      return '<div class="text-center py-10">' +
        '<div class="text-on-surface-variant/40 mb-2"><span class="material-symbols-outlined text-[32px]">call</span></div>' +
        '<div class="text-sm text-on-surface-variant">No calls yet</div></div>';
    }
    const rows = calls.map((c) => {
      const [ic, cls] = OUTCOME_ICON[c.outcome] || ["·", "text-on-surface-variant"];
      return '<tr class="border-b border-outline-variant/15 hover:bg-surface-container/30 transition-colors last:border-0">' +
        '<td class="py-3.5 pr-4 text-sm font-medium text-on-surface">' + esc(c.caller) + "</td>" +
        '<td class="py-3.5 pr-4 text-[13px] text-on-surface-variant">' + (c.goal ? esc(c.goal) : '<span class="text-on-surface-variant/40">—</span>') + "</td>" +
        '<td class="py-3.5 pr-4 text-sm"><span class="' + cls + ' font-medium">' + ic + " " + esc(c.outcome) + "</span></td>" +
        '<td class="py-3.5 pr-4 text-[13px] tabular-nums text-on-surface-variant">' + fmtDur(c.duration_ms) + "</td>" +
        '<td class="py-3.5 pr-4 text-[13px] tabular-nums font-medium">' + (c.cost == null ? '<span class="text-on-surface-variant/40">—</span>' : "₹" + c.cost) + "</td>" +
        '<td class="py-3.5 text-[11px] text-on-surface-variant/60 tabular-nums">' + fmtDate(c.time) + "</td></tr>";
    }).join("");
    const th = (t) => '<th class="pb-3 pr-4 text-[11px] font-semibold uppercase tracking-widest text-on-surface-variant/60 text-left">' + t + "</th>";
    return '<div class="overflow-x-auto"><table class="w-full">' +
      '<thead><tr>' + ["Caller", "Goal", "Outcome", "Duration", "Cost", "Time"].map(th).join("") + "</tr></thead>" +
      "<tbody>" + rows + "</tbody></table></div>";
  }

  // ---- Overview tab ---------------------------------------------------------
  async function renderOverviewTab(d, c) {
    const p = d.performance;
    const na = p.calls === 0;
    const parts = [];

    // ── DRAFT / READY: setup flow is the primary content ───────────────────
    if (d.status === "draft" || d.status === "ready") {
      parts.push(readinessPanel(d));
      parts.push(capabilityCard(d, null));
      c.innerHTML = parts.join("");
      bind("rp_deploy", "click", () => deployPanel(d));
      return;
    }

    // Fetch live config for the summary panel (voice / model / KB name / tools)
    let cfg = {};
    try { cfg = await api("/v1/agents/" + d.agent_id + "/config"); } catch (_) {}
    cfg = cfg || {};

    // ── ACTIVE / NEEDS_ATTENTION ─────────────────────────────────────────
    // 1. Issues banner — unmissable, only when real problems exist
    if (d.issues && d.issues.length) parts.push(issuesPanel(d.issues));

    // 2. Three signal cards — the business questions that matter
    parts.push(signalCards(p));

    // 3. Two-column: what the agent can do + how goals are performing
    const capCol   = capabilityCard(d, p);
    const goalsCol = goalsSummaryCard(d);
    parts.push('<div class="grid lg:grid-cols-2 gap-6 mb-7">' + capCol + goalsCol + "</div>");

    // 4. Recent activity strip
    parts.push(activityStrip(d));

    // Build the right-side summary panel (mirrors the Configure tab panel)
    const summaryPanel = buildOverviewSummaryPanel(d, cfg);

    // Two-column outer wrapper: main content left, summary panel right
    c.innerHTML =
      '<div class="flex gap-6 items-start">' +
        '<div class="flex-1 min-w-0">' + parts.join("") + "</div>" +
        summaryPanel +
      "</div>";

    bind("rp_deploy",     "click", () => deployPanel(d));
    bind("ov_test_agent", "click", () => testModal(d));
    bind("ov_deploy_btn", "click", () => deployPanel(d));
  }

  // ── Overview summary panel ─────────────────────────────────────────────────
  // The same compact card shown on the Configure tab, adapted for the Overview.
  function buildOverviewSummaryPanel(d, cfg) {
    const r = d.readiness;
    const progressPct = r.total > 0 ? Math.round((r.completed / r.total) * 100) : 0;

    const vs        = cfg.voice_settings  || {};
    const ms        = cfg.model_settings  || {};
    const toolNames = cfg.tool_names      || [];
    const kbId      = cfg.knowledge_base_id || "";

    const selSpeaker = vs.speaker || "";
    const speakerLbl = selSpeaker ? selSpeaker.charAt(0).toUpperCase() + selSpeaker.slice(1) : "Not set";
    const modelLbl   = ms.llm_model === "sarvam-105b" ? "Reasoning" : ms.llm_model ? "Fast conversation" : "Not set";
    const toolsLbl   = toolNames.length ? toolNames.length + " enabled" : "None enabled";
    const kbLbl      = kbId ? (cfg.knowledge_base_id ? "Connected" : "None") : "None";
    const langStr    = d.languages && d.languages.length ? d.languages.join(" \u00b7 ") : "Not set";

    const statusBadge = d.status === "needs_attention"
      ? '<span class="inline-flex items-center gap-1 text-[12px] text-[#b45309]"><span class="material-symbols-outlined text-[13px]">warning_amber</span>Needs attention</span>'
      : '<span class="inline-flex items-center gap-1 text-[12px] text-secondary"><span style="width:6px;height:6px;border-radius:9999px;background:#006a61;display:inline-block"></span>' + esc(d.status) + "</span>";

    const sRow = (label, val, dim) =>
      '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10 last:border-0">' +
      '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">' + esc(label) + "</span>" +
      '<span class="text-[13px] font-medium text-right truncate ' + (dim ? "text-on-surface-variant/40" : "text-on-surface") + '">' + esc(val) + "</span></div>";

    return (
      '<div class="shrink-0 flex flex-col gap-0 bg-surface-container-lowest border border-outline-variant/30 rounded-2xl shadow-sm overflow-hidden" style="width:260px">' +

      // Identity
      '<div class="px-4 pt-4 pb-3 border-b border-outline-variant/15">' +
        '<div class="font-semibold text-[14px] text-on-surface leading-tight mb-1">' + esc(d.name) + "</div>" +
        statusBadge +
      "</div>" +

      // Config snapshot
      '<div class="px-4 py-2.5 border-b border-outline-variant/15">' +
        sRow("Languages", langStr,    false) +
        sRow("Voice",     speakerLbl, !selSpeaker) +
        sRow("Model",     modelLbl,   !ms.llm_model) +
        sRow("Tools",     toolsLbl,   !toolNames.length) +
        sRow("Knowledge", kbLbl,      !kbId) +
      "</div>" +

      // Setup progress
      '<div class="px-4 py-3 border-b border-outline-variant/15">' +
        '<div class="flex items-center justify-between mb-2">' +
          '<span class="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant/50">Setup progress</span>' +
          '<span class="text-[12px] font-semibold ' + (r.completed === r.total ? "text-secondary" : "text-on-surface") + '">' + r.completed + "/" + r.total + "</span>" +
        "</div>" +
        '<div class="h-1 bg-outline-variant/20 rounded-full mb-2.5 overflow-hidden">' +
          '<div style="width:' + progressPct + '%;height:100%;border-radius:9999px;background:' + (r.completed === r.total ? "#006a61" : "#4f46e5") + ';transition:width 0.4s ease"></div>' +
        "</div>" +
        '<div class="grid grid-cols-2 gap-x-2 gap-y-1">' +
        r.items.map((i) =>
          '<div class="flex items-center gap-1 text-[11px] ' + (i.done ? "text-secondary font-medium" : "text-on-surface-variant/45") + '">' +
          '<span class="material-symbols-outlined text-[12px]"' + (i.done ? ' style="font-variation-settings:\'FILL\' 1"' : "") + ">" +
          (i.done ? "check_circle" : "radio_button_unchecked") + "</span>" +
          '<span class="truncate">' + esc(i.label) + "</span></div>"
        ).join("") +
        "</div>" +
        (r.ready
          ? '<button id="ov_deploy_btn" class="' + C.btn + ' w-full justify-center py-1 text-[13px] mt-2.5"><span class="material-symbols-outlined text-[14px]">rocket_launch</span>Deploy</button>'
          : "") +
      "</div>" +

      // Test Agent
      '<div class="px-4 py-3">' +
        '<button id="ov_test_agent" class="group w-full flex items-center justify-center gap-2 rounded-xl py-2.5 text-[13px] font-semibold text-primary-container border border-primary-container/25 bg-primary-container/6 hover:bg-primary-container/12 hover:border-primary-container/40 transition-all active:scale-[0.98]">' +
          '<span class="material-symbols-outlined text-[17px] group-hover:animate-pulse" style="font-variation-settings:\'FILL\' 1">mic</span>' +
          "Test Agent" +
        "</button>" +
        '<p class="text-[11px] text-on-surface-variant/45 text-center mt-1.5">Try a conversation before deploying.</p>' +
      "</div>" +

      "</div>"
    );
  }

  // ── What this agent can do ──────────────────────────────────────────────
  // Replaces the raw metric tiles that previously answered "what is configured".
  // Shows: tools attached, KB connected, languages handled, call count context.
  function capabilityCard(d, p) {
    const na = !p || p.calls === 0;
    const row = (ic, label, value, muted) =>
      '<div class="flex items-start gap-3 py-3 border-b border-outline-variant/10 last:border-0">' +
      '<span class="material-symbols-outlined text-[16px] text-on-surface-variant/50 mt-0.5">' + ic + "</span>" +
      '<div class="flex-1 min-w-0"><div class="text-[12px] text-on-surface-variant/60 mb-0.5">' + esc(label) + "</div>" +
      '<div class="text-sm ' + (muted ? "text-on-surface-variant" : "text-on-surface font-medium") + ' truncate">' + esc(value) + "</div></div></div>";

    // Tools: list names; we have d.readiness.items[key="tools"].done and
    // the config is fetched separately — we show the count from readiness.
    const hasTools  = d.readiness.items.find((i) => i.key === "tools")?.done;
    const hasKB     = d.readiness.items.find((i) => i.key === "knowledge")?.done;
    const hasPhone  = d.readiness.items.find((i) => i.key === "phone")?.done;

    const toolsVal  = hasTools  ? "Tools connected" : "No tools connected";
    const kbVal     = hasKB     ? "Knowledge base connected" : "No knowledge base";
    const phoneVal  = hasPhone  ? (d.phone_number || "Assigned") : "No phone number";
    const langVal   = d.languages && d.languages.length ? d.languages.join(" · ") : "No calls yet";

    var callsContext;
    if (na) {
      callsContext = '<div class="mt-4 pt-4 border-t border-outline-variant/10 flex items-center gap-2 text-[13px] text-on-surface-variant">' +
        '<span class="material-symbols-outlined text-[16px]">info</span>No calls handled yet — make a test call to verify behaviour.</div>';
    } else {
      callsContext = '<div class="mt-4 pt-4 border-t border-outline-variant/10 flex items-center justify-between text-[13px]">' +
        '<span class="text-on-surface-variant">' + p.calls + ' calls · ' + fmtDur(p.average_duration_ms) + ' avg</span>' +
        '<span class="text-on-surface font-medium">' + p.successful_calls + ' successful</span></div>';
    }

    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm h-full">' +
      '<div class="font-semibold text-on-surface mb-1">This agent can</div>' +
      '<p class="text-[13px] text-on-surface-variant mb-4">What this agent is configured to do on every call.</p>' +
      row("build",    "Tools",         toolsVal,  !hasTools) +
      row("menu_book","Knowledge",     kbVal,     !hasKB) +
      row("language", "Languages",     langVal,    na) +
      row("call",     "Phone number",  phoneVal,  !hasPhone) +
      callsContext +
      "</div>";
  }

  // ── Goals summary card ───────────────────────────────────────────────────
  // Shows business goal performance. This is the most important business-level
  // data — promoted from secondary bottom section to centre of the page.
  function goalsSummaryCard(d) {
    const goalRows = goalPerfList(d.goals);
    const configuredCount = d.goals_count || 0;
    const noGoals = !d.goals || !d.goals.length;
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm h-full">' +
      '<div class="flex items-start justify-between gap-2 mb-1">' +
      '<div class="font-semibold text-on-surface">Business Goals</div>' +
      '<a href="#/agents/' + esc(d.agent_id) + '/goals" class="text-[12px] font-medium text-primary-container hover:underline shrink-0">' +
      (configuredCount === 0 ? "Add a job" : "Manage") + "</a></div>" +
      '<p class="text-[13px] text-on-surface-variant mb-4">' +
      (configuredCount === 0
        ? "Define what success looks like for this agent."
        : configuredCount + " goal" + (configuredCount === 1 ? "" : "s") + " configured.") +
      "</p>" +
      (noGoals && configuredCount === 0
        ? '<div class="rounded-xl border border-dashed border-outline-variant/40 py-8 text-center">' +
          '<span class="material-symbols-outlined text-[28px] text-on-surface-variant/30">flag</span>' +
          '<div class="text-sm text-on-surface-variant mt-2">No goals yet</div>' +
          '<p class="text-[12px] text-on-surface-variant/60 mt-0.5">Add a goal to measure what matters.</p></div>'
        : goalRows) +
      "</div>";
  }

  // ── Latest activity strip ────────────────────────────────────────────────
  // Replaces the full recent-calls table (which belongs on the Calls tab).
  // Just enough context to confirm the agent is working or flag anomalies.
  function activityStrip(d) {
    const calls = (d.recent_calls || []).slice(0, 4);
    if (!calls.length) return "";
    const rows = calls.map((c) => {
      const [ic, cls] = OUTCOME_ICON[c.outcome] || ["·", "text-on-surface-variant"];
      return '<div class="flex items-center gap-4 py-3 border-b border-outline-variant/10 last:border-0">' +
        '<div class="w-8 h-8 rounded-full bg-surface-container flex items-center justify-center shrink-0">' +
        '<span class="material-symbols-outlined text-[15px] text-on-surface-variant/50">person</span></div>' +
        '<div class="flex-1 min-w-0">' +
        '<div class="text-sm font-medium text-on-surface truncate">' + esc(c.caller || "Unknown") + "</div>" +
        '<div class="text-[12px] text-on-surface-variant/60">' + fmtDate(c.time) + "</div></div>" +
        '<span class="' + cls + ' text-[13px] font-medium shrink-0">' + ic + " " + esc(c.outcome) + "</span>" +
        '<span class="text-[12px] tabular-nums text-on-surface-variant/60 shrink-0 w-16 text-right">' + fmtDur(c.duration_ms) + "</span>" +
        "</div>";
    }).join("");
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm mb-6">' +
      '<div class="flex items-center justify-between mb-4">' +
      '<div class="font-semibold text-on-surface">Recent activity</div>' +
      '<a href="#/agents/' + esc(d.agent_id) + '/calls" class="text-[12px] font-medium text-primary-container hover:underline">View all calls</a></div>' +
      rows + "</div>";
  }

  async function renderConfigureTab(d, c) {
    c.innerHTML = '<div class="text-sm text-on-surface-variant p-2">Loading\u2026</div>';

    let cfg = {}, tools = [], kbs = [];
    try { cfg = await api("/v1/agents/" + d.agent_id + "/config"); } catch (e) { cfg = {}; }
    try { tools = await api("/v1/tools"); } catch (e) { tools = []; }
    try { kbs = await api("/v1/knowledge-bases"); } catch (e) { kbs = []; }
    cfg = cfg || {}; tools = tools || []; kbs = kbs || [];

    const vs = cfg.voice_settings || {};
    const ms = cfg.model_settings || {};
    const toolNames = cfg.tool_names || [];

    // ── Voice speaker list ──────────────────────────────────────────────────
    // Only speakers the Sarvam bulbul:v3 voice accepts; v2-only names (anushka, abhilash, ...)
    // are rejected by the runtime, which would then fall back to a default voice.
    const FEMALE = ["ritu","pooja","simran","kavya","ishita","shreya","priya","neha","roopa",
      "suhani","rupali","tanya","shruti","kavitha"];
    const MALE = ["shubh","rahul","amit","ratan","rohan","dev","manan","sumit","aditya","kabir","varun","aayan",
      "ashutosh","advait"];
    const selSpeaker = vs.speaker || "ashutosh";
    const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
    const opt = (s) => '<option value="' + esc(s) + '"' + (s === selSpeaker ? " selected" : "") + ">" + esc(cap(s)) + "</option>";
    const speakerOpts =
      (FEMALE.includes(selSpeaker) || MALE.includes(selSpeaker) ? "" :
        '<optgroup label="Current (not available on bulbul:v3)">' + opt(selSpeaker) + "</optgroup>") +
      '<optgroup label="Female voices">' + FEMALE.map(opt).join("") + "</optgroup>" +
      '<optgroup label="Male voices">' + MALE.map(opt).join("") + "</optgroup>";

    // ── Pace and expressiveness as friendly named options ───────────────────
    // Raw numeric values stored in voice_settings; we map to/from friendly names.
    const rawPace = vs.pace == null ? 1.0 : vs.pace;
    const rawTemp = vs.temperature == null ? 0.7 : vs.temperature;
    const PACE_OPTS = [["0.8","Slow"],["1.0","Normal"],["1.2","Fast"]];
    const TEMP_OPTS = [["0.4","Flat"],["0.7","Balanced"],["1.0","Expressive"]];
    const nearestPace = PACE_OPTS.reduce((a,b) => Math.abs(parseFloat(b[0])-rawPace) < Math.abs(parseFloat(a[0])-rawPace) ? b : a)[0];
    const nearestTemp = TEMP_OPTS.reduce((a,b) => Math.abs(parseFloat(b[0])-rawTemp) < Math.abs(parseFloat(a[0])-rawTemp) ? b : a)[0];
    // Which language speech recognition listens in. Benchmarked 2026-09-23; see the note beside it.
    const selStt = vs.stt_language === "auto" ? "auto" : "configured";
    const STT_OPTS = [["configured", "Keep to this agent's language"],
                      ["auto", "Detect the caller's language"]];
    const sttOpts = STT_OPTS.map(([v, l]) =>
      '<option value="' + v + '"' + (v === selStt ? " selected" : "") + ">" + esc(l) + "</option>").join("");
    const paceOpts  = PACE_OPTS.map(([v,l]) => '<option value="' + v + '"' + (v===nearestPace?" selected":"") + ">" + l + "</option>").join("");
    const tempOpts  = TEMP_OPTS.map(([v,l]) => '<option value="' + v + '"' + (v===nearestTemp?" selected":"") + ">" + l + "</option>").join("");

    // ── Model ───────────────────────────────────────────────────────────────
    const selModel = ms.llm_model || "sarvam-105b-conversations";
    const MODELS = [
      ["sarvam-105b-conversations","Fast conversation model"],
      ["sarvam-105b","Reasoning model"]
    ];
    const modelOpts = MODELS.map(([v,l]) =>
      '<option value="' + v + '"' + (v===selModel?" selected":"") + ">" + esc(l) + "</option>").join("");

    // ── Readiness strip ───────────────────────────────────────────────────────
    const r = d.readiness;

    // ── Agent summary for right panel ─────────────────────────────────────────
    const selKb = cfg.knowledge_base_id || "";
    const kbName = selKb ? (kbs.find((k) => k.id === selKb) || {}).name || "—" : "None";
    const enabledCount = toolNames.length;
    const langStr = d.languages && d.languages.length ? d.languages.join(" \u00b7 ") : "Not set";
    const statusBadge = d.status === "needs_attention"
      ? '<span class="inline-flex items-center gap-1 text-xs text-[#b45309]"><span class="material-symbols-outlined text-[13px]">warning_amber</span>Needs attention</span>'
      : '<span class="inline-flex items-center gap-1 text-xs text-secondary"><span style="width:6px;height:6px;border-radius:9999px;background:#006a61;display:inline-block"></span>' + esc(d.status) + "</span>";

    const summaryRow = (label, val) =>
      '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10 last:border-0">' +
      '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">' + esc(label) + "</span>" +
      '<span class="text-[13px] font-medium text-on-surface text-right truncate">' + val + "</span></div>";

    // ── Main layout ───────────────────────────────────────────────────────────
    // Compact input label helper
    const lbl = (text, ic) =>
      '<label class="flex items-center gap-1 text-[11px] font-semibold text-on-surface-variant/60 mb-1 uppercase tracking-wide">' +
      (ic ? '<span class="material-symbols-outlined text-[12px]">' + ic + "</span>" : "") +
      esc(text) + "</label>";

    // Progress bar width for right panel
    const progressPct = r.total > 0 ? Math.round((r.completed / r.total) * 100) : 0;

    c.innerHTML =
      '<div class="flex gap-5 items-start">' +

      // ════════════════════════ LEFT COLUMN ════════════════════════════════
      '<div class="flex-1 min-w-0">' +

        // Save bar — shows dot + pulsing button when dirty
        '<div class="flex items-center justify-between gap-3 mb-3 pb-2.5 border-b border-outline-variant/20">' +
          '<span id="cf_msg" class="text-[12px] text-on-surface-variant/50 flex items-center gap-1.5"></span>' +
          '<div class="flex items-center gap-2">' +
            '<button id="cf_cancel" class="' + C.ghost + ' py-1 px-3 text-[13px] opacity-0 pointer-events-none transition-opacity" disabled>Discard</button>' +
            '<button id="cf_save" class="' + C.btn + ' py-1 px-3 text-[13px] opacity-50 cursor-default transition-all" disabled>Save changes</button>' +
          '</div>' +
        '</div>' +

        // ── 1: Name + Description ─────────────────────────────────────────
        '<div class="mb-3">' +
          '<div class="grid grid-cols-2 gap-2.5">' +
            '<div class="cf-field-group">' +
              lbl("Agent name", "badge") +
              '<input id="cf_name" autocomplete="off" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]" value="' + esc(d.name) + '"/>' +
            '</div>' +
            '<div class="cf-field-group">' +
              lbl("Description", "notes") +
              '<input id="cf_desc" autocomplete="off" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]" value="' + esc(d.description || "") + '" placeholder="What this agent does"/>' +
            '</div>' +
          '</div>' +
        '</div>' +

        // ── 2: Instructions ──────────────────────────────────────────────
        '<div class="mb-3">' +
          '<div class="flex items-baseline justify-between mb-1">' +
            lbl("Agent instructions", "description") +
            '<span id="cf_prompt_ct" class="text-[11px] text-on-surface-variant/40 -mt-1"></span>' +
          '</div>' +
          '<textarea id="cf_prompt" rows="3" class="' + C.input + ' text-[13px] resize-none transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]" placeholder="You are a warm, efficient voice receptionist for...">' +
          esc(cfg.prompt || "") + '</textarea>' +
        '</div>' +

        // ── 3: Voice ──────────────────────────────────────────────────────
        '<div class="mb-3">' +
          '<div class="grid grid-cols-3 gap-2.5">' +
            '<div>' +
              lbl("Speaker", "record_voice_over") +
              '<select id="cf_voice" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' + speakerOpts + "</select>" +
            '</div>' +
            '<div>' +
              lbl("Pace", "speed") +
              '<select id="cf_pace" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' + paceOpts + "</select>" +
            '</div>' +
            '<div>' +
              lbl("Expressiveness", "auto_awesome") +
              '<select id="cf_temp" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' + tempOpts + "</select>" +
            '</div>' +
            '<div>' +
              lbl("Callers who switch language", "translate") +
              '<select id="cf_sttlang" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' + sttOpts + "</select>" +
              '<p class="text-[11px] text-on-surface-variant mt-1 leading-relaxed">' +
              "Measured: keeping to the agent's language transcribes it exactly but garbles anything " +
              "else. Detecting the language per sentence lets the agent follow a caller who switches, " +
              "and slightly degrades its own language. Pick by who calls you.</p>" +
            '</div>' +
          '</div>' +
        '</div>' +

        // ── 4: Model + Knowledge ──────────────────────────────────────────
        '<div class="grid grid-cols-2 gap-2.5 mb-3">' +
          '<div>' +
            lbl("AI model", "psychology") +
            '<select id="cf_model" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' + modelOpts + "</select>" +
          '</div>' +
          '<div>' +
            lbl("Knowledge base", "menu_book") +
            (kbs.length
              ? '<select id="cf_kb" class="' + C.input + ' py-1.5 text-[13px] transition-shadow focus:shadow-[0_0_0_3px_rgba(79,70,229,0.12)]">' +
                  '<option value=""' + (selKb===""?" selected":"") + ">None</option>" +
                  kbs.map((kb) => '<option value="' + esc(kb.id) + '"' + (kb.id===selKb?" selected":"") + ">" + esc(kb.name) + "</option>").join("") +
                  "</select>"
              : '<div class="' + C.input + ' py-1.5 text-[13px] text-on-surface-variant/50 flex items-center">None &mdash; <a href="#/knowledge" class="text-primary-container hover:underline ml-1">create one</a></div>') +
          '</div>' +
        '</div>' +

        // ── 5: Tools ──────────────────────────────────────────────────────
        '<div>' +
          '<div class="flex items-center justify-between mb-1">' +
            lbl("Tools", "build") +
            (tools.length
              ? '<span id="cf_tools_ct" class="text-[11px] text-on-surface-variant/40">' +
                toolNames.filter((n) => tools.find((t) => t.name===n && t.enabled)).length + ' of ' + tools.filter((t) => t.enabled).length + ' enabled</span>'
              : "") +
          '</div>' +
          (tools.length
            ? '<div class="flex flex-wrap gap-1.5" id="cf-chips">' +
              tools.map((t) => {
                const on = toolNames.includes(t.name);
                const disabled = !t.enabled;
                const label = esc(t.name.replace(/_/g, " "));
                return '<button type="button" data-tool="' + esc(t.name) + '" class="cf-chip inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[12px] font-medium border select-none ' +
                  'transition-all duration-150 active:scale-95 ' +
                  (disabled
                    ? "opacity-35 cursor-not-allowed border-outline-variant/25 text-on-surface-variant bg-transparent"
                    : on
                      ? "bg-primary-container/12 border-primary-container/50 text-primary-container shadow-[0_0_0_1px_rgba(79,70,229,0.15)]"
                      : "bg-surface-container border-outline-variant/35 text-on-surface-variant hover:bg-surface-container-high hover:border-outline-variant/60 hover:text-on-surface") + '"' +
                  (disabled ? " disabled" : "") + ">" +
                  (on && !disabled
                    ? '<span class="material-symbols-outlined text-[12px] text-primary-container" style="font-variation-settings:\'FILL\' 1">check_circle</span>'
                    : '<span class="material-symbols-outlined text-[12px] text-on-surface-variant/30">circle</span>') +
                  label + "</button>";
              }).join("") + "</div>"
            : '<span class="text-[13px] text-on-surface-variant">No tools. <a href="#/tools" class="text-primary-container hover:underline">Add tools</a></span>') +
        '</div>' +

      '</div>' + // end left column

      // ════════════════════════ RIGHT COLUMN ═══════════════════════════════
      '<div class="shrink-0 bg-surface-container-lowest border border-outline-variant/30 rounded-2xl shadow-sm overflow-hidden" style="width:260px">' +

        // Agent identity
        '<div class="px-4 pt-4 pb-3 border-b border-outline-variant/15">' +
          '<div class="font-semibold text-[14px] text-on-surface leading-tight">' + esc(d.name) + "</div>" +
          '<div class="mt-1">' + statusBadge + "</div>" +
        '</div>' +

        // Config snapshot — live updates via JS
        '<div class="px-4 py-2.5 border-b border-outline-variant/15" id="cf-snapshot">' +
          '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10">' +
            '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">Languages</span>' +
            '<span class="text-[13px] font-medium text-on-surface text-right truncate">' + esc(langStr) + "</span>" +
          '</div>' +
          '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10">' +
            '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">Voice</span>' +
            '<span id="snap_voice" class="text-[13px] font-medium text-on-surface text-right truncate">' + esc(selSpeaker.charAt(0).toUpperCase() + selSpeaker.slice(1)) + "</span>" +
          '</div>' +
          '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10">' +
            '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">Model</span>' +
            '<span id="snap_model" class="text-[13px] font-medium text-on-surface text-right truncate">' + esc(selModel === "sarvam-105b-conversations" ? "Fast conversation" : "Reasoning") + "</span>" +
          '</div>' +
          '<div class="flex items-baseline justify-between gap-2 py-1.5 border-b border-outline-variant/10">' +
            '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">Tools</span>' +
            '<span id="snap_tools" class="text-[13px] font-medium text-right truncate ' +
            (enabledCount ? "text-on-surface" : "text-on-surface-variant/40") + '">' +
            (enabledCount ? enabledCount + " enabled" : "None enabled") + "</span>" +
          '</div>' +
          '<div class="flex items-baseline justify-between gap-2 py-1.5">' +
            '<span class="text-[11px] text-on-surface-variant/60 uppercase tracking-widest shrink-0">Knowledge</span>' +
            '<span id="snap_kb" class="text-[13px] font-medium text-right truncate ' +
            (kbName !== "None" ? "text-on-surface" : "text-on-surface-variant/40") + '">' + esc(kbName) + "</span>" +
          '</div>' +
        '</div>' +

        // Setup progress — with progress bar
        '<div class="px-4 py-3 border-b border-outline-variant/15">' +
          '<div class="flex items-center justify-between mb-2">' +
            '<span class="text-[11px] font-semibold uppercase tracking-wider text-on-surface-variant/50">Setup progress</span>' +
            '<span class="text-[12px] font-semibold ' + (r.completed === r.total ? "text-secondary" : "text-on-surface") + '">' + r.completed + "/" + r.total + "</span>" +
          '</div>' +
          // Progress bar
          '<div class="h-1 bg-outline-variant/20 rounded-full mb-2.5 overflow-hidden">' +
            '<div style="width:' + progressPct + '%;height:100%;border-radius:9999px;background:' + (r.completed===r.total?"#006a61":"#4f46e5") + ';transition:width 0.4s ease"></div>' +
          '</div>' +
          '<div class="grid grid-cols-2 gap-x-2 gap-y-1">' +
          r.items.map((i) =>
            '<div class="flex items-center gap-1 text-[11px] ' + (i.done ? "text-secondary font-medium" : "text-on-surface-variant/45") + '">' +
            '<span class="material-symbols-outlined text-[12px]" style="' + (i.done ? "font-variation-settings:\'FILL\' 1" : "") + '">' +
            (i.done ? "check_circle" : "radio_button_unchecked") + "</span>" +
            '<span class="truncate">' + esc(i.label) + "</span></div>"
          ).join("") +
          '</div>' +
          (r.ready
            ? '<button id="cf_deploy" class="' + C.btn + ' w-full justify-center py-1 text-[13px] mt-2.5"><span class="material-symbols-outlined text-[14px]">rocket_launch</span>Deploy</button>'
            : "") +
        '</div>' +

        // Test Agent
        '<div class="px-4 py-3">' +
          '<button id="cf_test" class="group w-full flex items-center justify-center gap-2 relative overflow-hidden rounded-xl py-2.5 text-[13px] font-semibold text-primary-container border border-primary-container/25 bg-primary-container/6 hover:bg-primary-container/12 hover:border-primary-container/40 transition-all active:scale-[0.98]">' +
            '<span class="material-symbols-outlined text-[17px] group-hover:animate-pulse" style="font-variation-settings:\'FILL\' 1">mic</span>' +
            'Test Agent' +
          '</button>' +
          '<p class="text-[11px] text-on-surface-variant/45 text-center mt-1.5">Try a conversation before deploying.</p>' +
        '</div>' +

      '</div>' + // end right column
      '</div>'; // end two-col

    // ── Bind interactions ─────────────────────────────────────────────────────

    // ── Save bar state ────────────────────────────────────────────────────────
    // Start clean — save button is dimmed and disabled, discard is hidden
    let isDirty = false;
    function setDirty(dirty) {
      isDirty = dirty;
      const msg     = document.getElementById("cf_msg");
      const saveBtn = document.getElementById("cf_save");
      const discBtn = document.getElementById("cf_cancel");
      if (!msg || !saveBtn || !discBtn) return;
      if (dirty) {
        msg.innerHTML = '<span style="width:6px;height:6px;border-radius:9999px;background:#b45309;display:inline-block"></span>' +
          '<span class="text-[#b45309]">Unsaved changes</span>';
        saveBtn.disabled = false;
        saveBtn.className = saveBtn.className.replace("opacity-50 cursor-default", "");
        discBtn.disabled = false;
        discBtn.className = discBtn.className.replace("opacity-0 pointer-events-none", "opacity-100");
      } else {
        msg.innerHTML = "";
        saveBtn.disabled = true;
        if (!saveBtn.className.includes("opacity-50")) saveBtn.className += " opacity-50 cursor-default";
        discBtn.disabled = true;
        discBtn.className = discBtn.className.replace("opacity-100", "opacity-0 pointer-events-none");
      }
    }
    function markUnsaved() { setDirty(true); }

    // ── Textarea character count ───────────────────────────────────────────────
    function updatePromptCount() {
      const ta  = document.getElementById("cf_prompt");
      const ct  = document.getElementById("cf_prompt_ct");
      if (!ta || !ct) return;
      const len = ta.value.length;
      ct.textContent = len > 0 ? len + " chars" : "";
      ct.className = "text-[11px] " + (len > 2000 ? "text-[#b45309]" : "text-on-surface-variant/40") + " -mt-1";
    }
    updatePromptCount();
    const promptEl = document.getElementById("cf_prompt");
    if (promptEl) promptEl.addEventListener("input", () => { updatePromptCount(); markUnsaved(); });

    // ── Live right-panel snapshot ─────────────────────────────────────────────
    function refreshSnapshot() {
      const snapVoice = document.getElementById("snap_voice");
      const snapModel = document.getElementById("snap_model");
      const snapTools = document.getElementById("snap_tools");
      const snapKb    = document.getElementById("snap_kb");
      const voiceEl   = document.getElementById("cf_voice");
      const modelEl2  = document.getElementById("cf_model");
      const kbEl2     = document.getElementById("cf_kb");
      if (snapVoice && voiceEl) {
        const v = voiceEl.value;
        snapVoice.textContent = v.charAt(0).toUpperCase() + v.slice(1);
      }
      if (snapModel && modelEl2) {
        snapModel.textContent = modelEl2.value === "sarvam-105b-conversations" ? "Fast conversation" : "Reasoning";
      }
      if (snapTools) {
        const active = Array.from(document.querySelectorAll(".cf-chip:not([disabled])"))
          .filter((b) => b.getAttribute("class").includes("bg-primary-container")).length;
        const total2 = document.querySelectorAll(".cf-chip:not([disabled])").length;
        if (active > 0) {
          snapTools.textContent = active + " enabled";
          snapTools.className = snapTools.className.replace("text-on-surface-variant/40","text-on-surface");
        } else {
          snapTools.textContent = "None enabled";
          snapTools.className = snapTools.className.replace("text-on-surface","text-on-surface-variant/40");
        }
        const ctEl = document.getElementById("cf_tools_ct");
        if (ctEl) ctEl.textContent = active + " of " + total2 + " enabled";
      }
      if (snapKb && kbEl2) {
        const kbOpt = kbEl2.options[kbEl2.selectedIndex];
        const kbLabel = kbOpt ? kbOpt.textContent : "None";
        snapKb.textContent = kbLabel;
        if (kbLabel === "None") {
          snapKb.className = snapKb.className.replace("text-on-surface","text-on-surface-variant/40");
        } else {
          snapKb.className = snapKb.className.replace("text-on-surface-variant/40","text-on-surface");
        }
      }
    }

    // ── Tool chip toggles — smooth, with icon swap ─────────────────────────────
    document.querySelectorAll(".cf-chip:not([disabled])").forEach((btn) => {
      btn.addEventListener("click", () => {
        const on = btn.getAttribute("class").includes("bg-primary-container");
        const ico = btn.querySelector(".material-symbols-outlined");
        if (on) {
          btn.className = btn.className
            .replace("bg-primary-container/12", "bg-surface-container")
            .replace("border-primary-container/50", "border-outline-variant/35")
            .replace("text-primary-container", "text-on-surface-variant hover:bg-surface-container-high hover:border-outline-variant/60 hover:text-on-surface")
            .replace("shadow-[0_0_0_1px_rgba(79,70,229,0.15)]", "");
          if (ico) { ico.textContent = "circle"; ico.style = ""; ico.className = "material-symbols-outlined text-[12px] text-on-surface-variant/30"; }
        } else {
          btn.className = btn.className
            .replace("bg-surface-container", "bg-primary-container/12")
            .replace("border-outline-variant/35", "border-primary-container/50")
            .replace("text-on-surface-variant hover:bg-surface-container-high hover:border-outline-variant/60 hover:text-on-surface", "text-primary-container shadow-[0_0_0_1px_rgba(79,70,229,0.15)]");
          if (ico) { ico.textContent = "check_circle"; ico.style = "font-variation-settings:'FILL' 1"; ico.className = "material-symbols-outlined text-[12px] text-primary-container"; }
        }
        refreshSnapshot();
        markUnsaved();
      });
    });

    // ── Field change listeners ─────────────────────────────────────────────────
    ["cf_name","cf_desc","cf_voice","cf_pace","cf_temp","cf_sttlang","cf_model","cf_kb"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("change", () => { refreshSnapshot(); markUnsaved(); });
      if (el && el.tagName === "INPUT") el.addEventListener("input", markUnsaved);
    });

    // Model hint update (kept for accessibility, targets no-longer-rendered element — harmless)
    const modelEl = document.getElementById("cf_model");
    if (modelEl) modelEl.addEventListener("change", refreshSnapshot);

    // Discard — re-render cleanly
    bind("cf_cancel", "click", () => renderConfigureTab(d, c));

    // Deploy
    bind("cf_deploy", "click", () => deployPanel(d));

    // Test
    bind("cf_test", "click", () => testModal(d));

    // Save
    bind("cf_save", "click", async () => {
      if (!isDirty) return;
      const msg = document.getElementById("cf_msg");
      if (msg) msg.innerHTML = '<span class="material-symbols-outlined text-[14px] text-on-surface-variant/60 animate-spin">progress_activity</span><span class="text-on-surface-variant/60">Saving\u2026</span>';
      try {
        const newName = document.getElementById("cf_name").value.trim();
        const newDesc = (document.getElementById("cf_desc").value || "").trim();
        if (newName && newName !== d.name) {
          await api("/v1/agents/" + d.agent_id, { method: "PATCH", body: { name: newName, description: newDesc || null } });
          d.name = newName; d.description = newDesc;
        } else if (newDesc !== (d.description || "")) {
          await api("/v1/agents/" + d.agent_id, { method: "PATCH", body: { description: newDesc || null } });
          d.description = newDesc;
        }

        // Pace and temp from friendly selects
        const paceVal = parseFloat(document.getElementById("cf_pace").value);
        const tempVal = parseFloat(document.getElementById("cf_temp").value);
        const voice_settings = Object.assign({}, cfg.voice_settings || {}, {
          speaker: document.getElementById("cf_voice").value,
          pace: isNaN(paceVal) ? 1.0 : paceVal,
          temperature: isNaN(tempVal) ? 0.7 : tempVal,
          stt_language: document.getElementById("cf_sttlang").value,
        });
        if (voice_settings.pitch == null) voice_settings.pitch = 0;
        if (voice_settings.sample_rate == null) voice_settings.sample_rate = 22050;

        // Tool names from toggled chips
        const tool_names = Array.from(document.querySelectorAll(".cf-chip:not([disabled])"))
          .filter((btn) => btn.getAttribute("class").includes("bg-primary-container"))
          .map((btn) => btn.dataset.tool);

        const promptVal = document.getElementById("cf_prompt").value.trim();
        const kbEl = document.getElementById("cf_kb");

        const saved = await api("/v1/agents/" + d.agent_id + "/config", { method: "PUT", body: {
          prompt: promptVal || null,
          voice_settings,
          model_settings: { llm_model: document.getElementById("cf_model").value },
          tool_names,
          knowledge_base_id: (kbEl && kbEl.value) || null,
        }});
        cfg = saved || cfg;
        // Show saved checkmark, then clear dirty state
        const msg2 = document.getElementById("cf_msg");
        if (msg2) {
          msg2.innerHTML = '<span class="material-symbols-outlined text-[14px] text-secondary" style="font-variation-settings:\'FILL\' 1">check_circle</span><span class="text-secondary">Saved</span>';
        }
        setDirty(false);
        setTimeout(() => { const m = document.getElementById("cf_msg"); if (m) m.innerHTML = ""; }, 2500);
      } catch (e) {
        const msg2 = document.getElementById("cf_msg");
        if (msg2) msg2.innerHTML = '<span class="text-error text-[12px]">' + esc(e.message) + "</span>";
      }
    });
  }

  // ---- Agent > Jobs tab ------------------------------------------------------
  // What the agent actually does on a call. A job is a goal declared as data on the agent's
  // workflow (typed questions, a confirmation, a tool to call); the runtime engine executes it.
  // The four receptionist jobs (appointments, questions, messages, transfer) are built in.
  const SLOT_TYPES = [
    ["text", "Free text — they answer in their own words"],
    ["choice", "One of a few options"],
    ["number", "A number"],
    ["phone", "Phone number"],
    ["name", "Person's name"],
    ["address", "Address"],
    ["pincode", "PIN code"],
    ["date", "Date"],
    ["time", "Time"],
    ["service", "One of your services"],
    ["booking_id", "Booking ID"],
  ];
  const JOB_LANGS = [["en-IN", "English"], ["hi-IN", "Hindi"], ["te-IN", "Telugu"]];
  const BUILTIN_TYPES = ["phone", "name", "date", "time", "service", "booking_id"];
  const humanise = (s) => String(s || "").replace(/_/g, " ").replace(/^./, (m) => m.toUpperCase());
  const slugify = (s) => String(s || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

  function langFields(base, values, placeholder) {
    return JOB_LANGS.map(([code, label], i) =>
      '<div class="flex items-center gap-2' + (i ? " mt-1.5" : "") + '">' +
      '<span class="w-6 shrink-0 text-[11px] font-medium text-on-surface-variant/80" title="' + esc(label) + '">' +
      esc(code.slice(0, 2).toUpperCase()) + "</span>" +
      '<input id="' + base + "-" + code + '" class="' + C.input + ' text-[13px]" ' +
      'placeholder="' + esc(i ? label + " (optional)" : placeholder) + '" value="' + esc((values || {})[code] || "") + '"/></div>').join("");
  }
  function readLangFields(base) {
    const out = {};
    JOB_LANGS.forEach(([code]) => {
      const el = document.getElementById(base + "-" + code);
      const v = el && el.value.trim();
      if (v) out[code] = v;
    });
    return out;
  }

  function slotRow(spec, i) {
    const s = spec || { name: "", type: "text", required: true, question: {}, options: {} };
    const opts = SLOT_TYPES.map(([v, label]) =>
      '<option value="' + v + '"' + (v === s.type ? " selected" : "") + ">" + esc(label) + "</option>").join("");
    const optionLines = Object.keys(s.options || {}).map((k) =>
      k + ": " + ((s.options[k] || []).join(", "))).join("\n");
    return '<div class="slot-row rounded-xl border border-outline-variant/40 p-3 mb-2" data-i="' + i + '">' +
      '<div class="flex flex-wrap items-center gap-2">' +
      '<input class="slot-name ' + C.input + ' flex-1 min-w-[8rem] text-[13px]" placeholder="what to call it, e.g. items" value="' + esc(s.name) + '"/>' +
      '<select class="slot-type ' + C.input + ' w-56 text-[13px]">' + opts + "</select>" +
      '<label class="flex items-center gap-1.5 text-xs text-on-surface-variant whitespace-nowrap">' +
      '<input type="checkbox" class="slot-req" ' + (s.required === false ? "" : "checked") + "/>Must have</label>" +
      '<button class="slot-del ' + C.ghost + ' px-2 py-1.5 text-xs hover:text-error hover:border-error/40">' + icon("delete", 14) + "</button></div>" +
      '<div class="slot-q mt-2 ' + (BUILTIN_TYPES.indexOf(s.type) >= 0 && !Object.keys(s.question || {}).length ? "hidden" : "") + '">' +
      '<div class="' + C.label + '">What the agent asks</div>' + langFields("slotq-" + i, s.question, "e.g. What would you like to order?") + "</div>" +
      '<div class="slot-opts mt-2 ' + (s.type === "choice" ? "" : "hidden") + '">' +
      '<div class="' + C.label + '">Options, one per line: <span class="font-normal">value: words callers might say</span></div>' +
      '<textarea class="slot-optlines ' + C.input + ' text-[13px]" rows="3" placeholder="cash: cash, नकद&#10;UPI: upi, gpay, phonepe">' + esc(optionLines) + "</textarea></div></div>";
  }

  function readSlots() {
    return [...document.querySelectorAll(".slot-row")].map((row) => {
      const name = slugify(row.querySelector(".slot-name").value);
      if (!name) return null;
      const type = row.querySelector(".slot-type").value;
      const spec = { name, type, required: row.querySelector(".slot-req").checked };
      const q = readLangFields("slotq-" + row.dataset.i);
      if (Object.keys(q).length) spec.question = q;
      if (type === "choice") {
        const options = {};
        (row.querySelector(".slot-optlines").value || "").split("\n").forEach((line) => {
          const [value, words] = line.split(":");
          const key = (value || "").trim();
          if (key) options[key] = (words || "").split(",").map((w) => w.trim()).filter(Boolean);
        });
        if (Object.keys(options).length) spec.options = options;
      }
      return spec;
    }).filter(Boolean);
  }

  function argRow(name, value, i) {
    return '<div class="arg-row flex items-center gap-2 mb-2" data-i="' + i + '">' +
      '<input class="arg-name ' + C.input + ' flex-1 text-[13px]" placeholder="field your system expects" value="' + esc(name || "") + '"/>' +
      '<span class="text-on-surface-variant text-sm">=</span>' +
      '<input class="arg-value ' + C.input + ' flex-1 text-[13px]" placeholder="{slot_name}" value="' + esc(value || "") + '"/>' +
      '<button class="arg-del ' + C.ghost + ' px-2 py-1.5 text-xs hover:text-error hover:border-error/40">' + icon("delete", 14) + "</button></div>";
  }
  function readArgs() {
    const out = {};
    [...document.querySelectorAll(".arg-row")].forEach((row) => {
      const k = row.querySelector(".arg-name").value.trim();
      const v = row.querySelector(".arg-value").value.trim();
      if (k && v) out[k] = v;
    });
    return out;
  }

  function jobSummary(job, tools) {
    const asks = (job.slots || []).map((s) => humanise(s.name)).join(", ");
    const toolName = (job.action || {}).tool;
    const tool = toolName && (tools || []).find((t) => t.name === toolName);
    let then;
    if (!toolName) then = "just confirms what it collected";
    else if (!tool) then = "calls " + esc(toolName) + ' <span class="text-error">(this tool no longer exists)</span>';
    else if (tool.kind === "record") then = 'saves it in <a href="#/requests" class="text-primary-container hover:underline">Requests</a>';
    else then = "sends it to " + esc(toolName);
    return '<div class="text-xs text-on-surface-variant mt-1">Starts when the caller says: ' +
      ((job.intents || []).length ? (job.intents || []).map((t) => '"' + esc(t) + '"').join(", ") : "—") + "</div>" +
      (asks ? '<div class="text-xs text-on-surface-variant mt-0.5">Asks for: ' + esc(asks) + "</div>" : "") +
      '<div class="text-xs text-on-surface-variant mt-0.5">Then: ' + then +
      (job.confirm_before_action === false ? "" : " · reads the details back before acting") + "</div>";
  }

  async function renderGoalsTab(d, c) {
    c.innerHTML = '<div class="text-sm text-on-surface-variant">Loading…</div>';
    let templates = [], cfg = null, tools = [], packs = [], suggested = {};
    try {
      [templates, cfg, tools, packs, suggested] = await Promise.all([
        api("/v1/role-templates").catch(() => []),
        api("/v1/agents/" + d.agent_id + "/config"),
        api("/v1/tools").catch(() => []),
        api("/v1/role-packs").catch(() => []),
        api("/v1/role-packs/suggested?agent_id=" + encodeURIComponent(d.agent_id)).catch(() => ({})),
      ]);
    } catch (e) { c.innerHTML = '<div class="text-sm text-error">' + esc(e.message) + "</div>"; return; }

    const workflow = (cfg && cfg.workflow) || {};
    const jobs = Array.isArray(workflow.goals) ? workflow.goals : [];
    const perf = {};
    (d.goals || []).forEach((g) => { perf[g.name] = g; });
    const editable = V.can.manageAgents();

    const builtinCard =
      '<div class="rounded-xl border border-outline-variant/40 bg-surface-container/40 p-4 mb-3">' +
      '<div class="flex items-center gap-2"><span class="font-medium text-sm">Built in</span>' +
      '<span class="' + C.pill + '">always on</span></div>' +
      '<div class="text-xs text-on-surface-variant mt-1">Books, reschedules and cancels appointments; answers questions from ' +
      'its knowledge; takes a message; hands over to a person. Nothing to configure here — add knowledge under ' +
      '<a href="#/agents/' + esc(d.agent_id) + '/knowledge" class="text-primary-container hover:underline">Knowledge</a>.</div></div>';

    const jobCards = jobs.map((job, i) => {
      const p = perf[job.name];
      const pct = p ? p.completion_rate : null;
      const pctColor = pct == null ? "#c7c4d8" : (pct >= 80 ? "#006a61" : (pct >= 50 ? "#b45309" : "#ba1a1a"));
      return '<div class="rounded-xl border border-outline-variant/40 bg-surface-container-lowest p-4 mb-3">' +
        '<div class="flex items-start justify-between gap-4">' +
        '<div class="min-w-0"><div class="flex items-center gap-2">' +
        '<span class="font-medium text-sm">' + esc(humanise(job.name)) + "</span>" +
        (pct != null ? '<span class="text-xs font-medium" style="color:' + pctColor + '">' + pct + "% completed</span>" : "") +
        "</div>" + jobSummary(job, tools) + "</div>" +
        (editable ? '<div class="flex gap-2 shrink-0">' +
          '<button class="job-edit ' + C.ghost + ' text-xs" data-i="' + i + '">' + icon("edit", 14) + "Edit</button>" +
          '<button class="job-del ' + C.ghost + ' text-xs hover:text-error hover:border-error/40" data-i="' + i + '">' +
          icon("delete", 14) + "Remove</button></div>" : "") +
        "</div></div>";
    }).join("");

    const templateCards = (templates || []).map((t, i) => {
      const added = jobs.some((j) => j.name === (t.goal || {}).name);
      return '<button data-t="' + i + '" class="job-tpl text-left rounded-xl border p-4 transition ' +
        (added ? "border-secondary/40 bg-secondary-container/20 opacity-70" :
          "border-outline-variant/40 bg-surface-container-lowest hover:border-primary-container hover:bg-primary-container/5") + '">' +
        '<div class="flex items-start justify-between gap-2"><div class="font-medium text-sm">' + esc(t.label) + "</div>" +
        (added ? '<span class="text-xs text-secondary shrink-0">Added</span>'
               : (t.needs_integration ? '<span class="' + C.pill + ' shrink-0">needs your system</span>' : "")) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-1">' + esc(t.summary) + "</div>" +
        '<div class="text-[11px] text-on-surface-variant/80 mt-2">' + esc(t.good_for) + "</div></button>";
    }).join("") +
      (editable ? '<button data-t="-1" class="job-tpl text-left rounded-xl border border-dashed border-outline-variant/60 p-4 ' +
        'hover:border-primary-container hover:bg-primary-container/5 transition"><div class="font-medium text-sm">Something else</div>' +
        '<div class="text-xs text-on-surface-variant mt-1">Write your own: the questions to ask, what to confirm, and which tool to call.</div></button>' : "");

    // One-click setup: the business type decides which jobs to add and what the receptionist
    // offers after an answer, and each job is fulfilled inside VoiceOps until the tenant connects
    // their own system. The recommendation is the server's - the same choice calls are made with.
    const recommended = (suggested && suggested.pack) || null;
    const scored = (packs || []).map((pk) => ({
      pack: pk,
      score: pk.key === recommended ? 1 : 0,
      done: (pk.jobs || []).length > 0 && (pk.jobs || []).every((k) => {
        const t = (templates || []).find((x) => x.key === k);
        return t && jobs.some((j) => j.name === t.goal.name);
      }) && (!pk.next_step || workflow.next_step === pk.next_step),
    })).sort((a, b) => b.score - a.score);
    const packCards = scored.map(({ pack, score, done }, i) =>
      '<button data-p="' + esc(pack.key) + '" class="job-pack text-left rounded-xl border p-4 transition ' +
      (done ? "border-secondary/40 bg-secondary-container/20 opacity-70"
            : "border-outline-variant/40 bg-surface-container-lowest hover:border-primary-container hover:bg-primary-container/5") + '">' +
      '<div class="flex items-start justify-between gap-2"><div class="font-medium text-sm">' + esc(pack.label) + "</div>" +
      (done ? '<span class="text-xs text-secondary shrink-0">Set up</span>'
            : (i === 0 && score > 0 ? '<span class="text-xs text-primary-container shrink-0">Recommended</span>' : "")) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-1">' + esc(pack.summary) + "</div>" +
      '<div class="text-[11px] text-on-surface-variant/80 mt-2">' + esc(pack.adds) + "</div></button>").join("");

    const setupBlock = editable && packCards
      ? '<div class="mb-8"><div class="font-semibold text-base mb-1">Set it up for me</div>' +
        '<p class="text-sm text-on-surface-variant mb-4">Pick what this business is. We add the jobs that fit and everything ' +
        'they need — no integration to build. What callers ask for lands in ' +
        '<a href="#/requests" class="text-primary-container hover:underline">Requests</a>.</p>' +
        '<div class="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">' + packCards + "</div></div>"
      : "";

    c.innerHTML = setupBlock +
      '<div class="mb-6"><div class="font-semibold text-base mb-1">What this agent does on a call</div>' +
      '<p class="text-sm text-on-surface-variant mb-4">Each job is a task the agent can complete on its own: it asks for what it needs, ' +
      'reads the details back, then calls your system. Callers reach a job by what they say.</p>' +
      builtinCard + jobCards + "</div>" +
      (editable
        ? '<div class="font-semibold text-base mb-1">Add a job</div>' +
          '<p class="text-sm text-on-surface-variant mb-4">Start from a ready-made one and change anything you like.</p>' +
          '<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">' + templateCards + "</div>"
        : "");

    document.querySelectorAll(".job-pack").forEach((b) => b.addEventListener("click", async () => {
      const pack = (packs || []).find((x) => x.key === b.dataset.p);
      const wanted = (pack.jobs || []).map((k) => (templates || []).find((t) => t.key === k)).filter(Boolean);
      if (!wanted.length) {
        // Nothing to install, but the choice still decides what callers are offered: keep it.
        if (pack.next_step && workflow.next_step !== pack.next_step) {
          try {
            await saveWorkflow(d, cfg, Object.assign({}, workflow, { next_step: pack.next_step }), null, []);
            toast("Set up — callers are offered an appointment after their questions.");
            renderGoalsTab(d, c);
          } catch (e) { toast(e.message, "error"); }
          return;
        }
        toast("Nothing to add — appointments, questions and messages are already built in.");
        return;
      }
      b.disabled = true;
      const label = b.innerHTML;
      b.innerHTML = '<div class="text-sm">Setting up…</div>';
      try {
        const workflowNext = Object.assign({}, (cfg && cfg.workflow) || {});
        const goals = (Array.isArray(workflowNext.goals) ? workflowNext.goals : []).slice();
        const toolNames = [];
        for (const t of wanted) {
          const toolName = ((t.goal.action || {}).tool) || "";
          if (toolName && !(tools || []).some((x) => x.name === toolName)) {
            // Keep it in VoiceOps: no URL, no endpoint, works on the next call.
            const created = await api("/v1/tools", { method: "POST", body: {
              name: toolName, kind: "record", description: t.label + " — kept in VoiceOps",
              input_schema: { required: [] }, timeout_ms: 2000, cost_inr: 0,
              config: { kind: t.record_kind || t.key } } });
            tools.push(created);
          }
          if (toolName) toolNames.push(toolName);
          const i = goals.findIndex((g) => g.name === t.goal.name);
          if (i >= 0) goals[i] = t.goal; else goals.push(t.goal);
          api("/v1/goals", { method: "POST", body: { agent_id: d.agent_id, name: t.goal.name,
            description: t.summary } }).catch(() => {});
        }
        workflowNext.goals = goals;
        // What this business offers after an answer: an appointment, or a call from the team.
        if (pack.next_step) workflowNext.next_step = pack.next_step;
        await saveWorkflow(d, cfg, workflowNext, null, toolNames);
        toast(wanted.length === 1 ? "Ready — " + wanted[0].label.toLowerCase() + " works on your next call."
                                  : wanted.length + " jobs added. They work on your next call.");
        renderGoalsTab(d, c);
      } catch (e) {
        toast(e.message, "error");
        b.disabled = false; b.innerHTML = label;
      }
    }));

    document.querySelectorAll(".job-tpl").forEach((b) => b.addEventListener("click", () => {
      const i = parseInt(b.dataset.t, 10);
      jobEditor(d, c, cfg, tools, null, i >= 0 ? templates[i] : null);
    }));
    document.querySelectorAll(".job-edit").forEach((b) => b.addEventListener("click", () =>
      jobEditor(d, c, cfg, tools, jobs[parseInt(b.dataset.i, 10)], null)));
    document.querySelectorAll(".job-del").forEach((b) => b.addEventListener("click", async () => {
      const job = jobs[parseInt(b.dataset.i, 10)];
      if (!confirm('Remove "' + humanise(job.name) + '"? The agent stops doing this on calls. Past call results are kept.')) return;
      const next = jobs.filter((j) => j.name !== job.name);
      try {
        await saveWorkflow(d, cfg, Object.assign({}, workflow, { goals: next }), null);
        toast("Job removed");
        renderGoalsTab(d, c);
      } catch (e) { toast(e.message, "error"); }
    }));
  }

  // Write the workflow back onto the agent's live config, keeping everything else as it is.
  async function saveWorkflow(d, cfg, workflow, toolName, extraTools) {
    const names = new Set(cfg.tool_names || []);
    if (toolName) names.add(toolName);
    (extraTools || []).forEach((n) => names.add(n));
    const body = {
      prompt: cfg.prompt,
      voice_settings: cfg.voice_settings || {},
      model_settings: cfg.model_settings || {},
      tool_names: [...names],
      knowledge_base_id: cfg.knowledge_base_id || null,
      workflow: (workflow.goals || []).length || Object.keys(workflow).length ? workflow : null,
    };
    const saved = await api("/v1/agents/" + d.agent_id + "/config", { method: "PUT", body });
    Object.assign(cfg, saved);
    return saved;
  }

  function jobEditor(d, c, cfg, tools, existing, template) {
    const job = existing
      ? JSON.parse(JSON.stringify(existing))
      : (template ? JSON.parse(JSON.stringify(template.goal)) : { name: "", intents: [], slots: [], action: {} });
    const originalName = existing ? existing.name : null;
    const suggested = template && template.tool;
    const action = job.action || {};
    const toolOptions = ['<option value="">No tool — just collect and confirm</option>']
      .concat((tools || []).map((t) => '<option value="' + esc(t.name) + '"' +
        (t.name === action.tool ? " selected" : "") + ">" + esc(t.name) + " · " +
        (t.kind === "record" ? "kept in VoiceOps" : esc(t.kind)) + "</option>"))
      .concat(['<option value="__record__">＋ Keep it in VoiceOps — no integration needed</option>',
        '<option value="__new__"' + (action.tool && !(tools || []).some((t) => t.name === action.tool) ? " selected" : "") +
        ">＋ Connect a new webhook…</option>"]).join("");

    const body =
      '<div class="space-y-5 max-h-[70vh] overflow-auto pr-1">' +
      '<div><label class="' + C.label + '">Name this job</label>' +
      '<input id="job-name" class="' + C.input + '" placeholder="e.g. take order" value="' + esc(humanise(job.name)) + '"/></div>' +

      '<div><label class="' + C.label + '">Start it when the caller says</label>' +
      '<input id="job-intents" class="' + C.input + '" placeholder="order, delivery, ऑर्डर, ఆర్డర్" value="' +
      esc((job.intents || []).join(", ")) + '"/>' +
      '<p class="text-xs text-on-surface-variant mt-1">Words or phrases, separated by commas. Add them in every language your callers use. ' +
      'Be specific: "where is my order" beats "order".</p></div>' +

      '<div><div class="flex items-center justify-between mb-1"><label class="' + C.label + ' mb-0">What it needs to collect</label>' +
      '<button id="job-add-slot" class="' + C.ghost + ' text-xs">' + icon("add", 14) + "Add</button></div>" +
      '<div id="job-slots">' + (job.slots || []).map((s, i) => slotRow(s, i)).join("") + "</div>" +
      '<p class="text-xs text-on-surface-variant">The agent asks for these one at a time, never twice, and understands answers in English, Hindi and Telugu.</p></div>' +

      '<div><label class="flex items-center gap-2 text-sm mb-2">' +
      '<input type="checkbox" id="job-confirm-on" ' + (job.confirm_before_action === false ? "" : "checked") + "/>" +
      "Read the details back and wait for a yes before acting</label>" +
      '<div id="job-confirm-wrap"><label class="' + C.label + '">What it reads back</label>' +
      langFields("job-confirm", job.confirm, "So that's {quantity} {items} to {address}. Shall I place it?") + "</div></div>" +

      '<div><label class="' + C.label + '">Then do this</label>' +
      '<select id="job-tool" class="' + C.input + '">' + toolOptions + "</select>" +
      '<div id="job-newtool" class="hidden mt-3 rounded-xl border border-outline-variant/40 p-3 space-y-2">' +
      '<input id="nt-name" class="' + C.input + ' text-[13px]" placeholder="tool name, e.g. create_order" value="' +
      esc(suggested ? suggested.name : (action.tool || "")) + '"/>' +
      '<input id="nt-url" class="' + C.input + ' text-[13px]" placeholder="https://your-system.example.com/voiceops"/>' +
      '<input id="nt-secret" type="password" class="' + C.input + ' text-[13px]" placeholder="signing secret your endpoint checks"/>' +
      '<input id="nt-map" class="' + C.input + ' text-[13px]" placeholder="field to read back, e.g. order_id" value="' +
      esc(suggested ? (suggested.response_map || "") : "") + '"/>' +
      '<p class="text-xs text-on-surface-variant">We POST {tool, arguments, call_id, idempotency_key} as JSON, signed with ' +
      'X-VoiceOps-Signature. ' + (suggested ? "Answer with " + esc(suggested.expects) : "Answer 2xx with a JSON object.") + "</p></div>" +
      '<div id="job-recordhint" class="hidden mt-3 rounded-xl border border-outline-variant/40 p-3">' +
      '<div class="text-xs text-on-surface-variant">Everything this job collects is kept in ' +
      '<a href="#/requests" class="text-primary-container hover:underline">Requests</a>, and the agent reads a short ' +
      'reference number back to the caller. Connect your own system whenever you are ready — the caller hears the same words.</div></div>' +
      '<div id="job-args-wrap" class="mt-3"><div class="flex items-center justify-between mb-1">' +
      '<span class="' + C.label + ' mb-0">What to send it</span>' +
      '<button id="job-add-arg" class="' + C.ghost + ' text-xs">' + icon("add", 14) + "Add</button></div>" +
      '<div id="job-args">' + Object.keys(action.args || {}).map((k, i) => argRow(k, action.args[k], i)).join("") + "</div></div></div>" +

      '<div><label class="' + C.label + '">What it says when the job is done</label>' +
      langFields("job-success", job.success, "Done. Your order number is {order_id}.") +
      '<p class="text-xs text-on-surface-variant mt-1">Use {slot_name} for anything it collected, or a field your system returns. ' +
      'A sentence whose value is missing is simply not said.</p></div>' +

      '<div id="job-err" class="text-error text-xs min-h-[16px]"></div>' +
      '<div class="flex justify-end gap-2 pt-1"><button id="job-cancel" class="' + C.ghost + '">Cancel</button>' +
      '<button id="job-save" class="' + C.btn + '">' + icon("check", 18) + "Save job</button></div></div>";

    modal(existing ? "Edit " + humanise(job.name) : (template ? template.label : "New job"),
      template ? template.summary : "The agent will do this on a call, on its own, in the caller's language.", body);

    let slotIndex = (job.slots || []).length;
    const slotsEl = document.getElementById("job-slots");
    const argsEl = document.getElementById("job-args");
    const wireSlot = (row) => {
      row.querySelector(".slot-del").addEventListener("click", () => row.remove());
      row.querySelector(".slot-type").addEventListener("change", (e) => {
        row.querySelector(".slot-opts").classList.toggle("hidden", e.target.value !== "choice");
        row.querySelector(".slot-q").classList.remove("hidden");
      });
    };
    [...slotsEl.querySelectorAll(".slot-row")].forEach(wireSlot);
    [...argsEl.querySelectorAll(".arg-row")].forEach((r) => r.querySelector(".arg-del").addEventListener("click", () => r.remove()));

    document.getElementById("job-add-slot").addEventListener("click", () => {
      slotsEl.insertAdjacentHTML("beforeend", slotRow(null, slotIndex++));
      wireSlot(slotsEl.lastElementChild);
    });
    document.getElementById("job-add-arg").addEventListener("click", () => {
      argsEl.insertAdjacentHTML("beforeend", argRow("", "", argsEl.children.length));
      const row = argsEl.lastElementChild;
      row.querySelector(".arg-del").addEventListener("click", () => row.remove());
    });
    const confirmToggle = document.getElementById("job-confirm-on");
    const confirmWrap = document.getElementById("job-confirm-wrap");
    const syncConfirm = () => confirmWrap.classList.toggle("hidden", !confirmToggle.checked);
    confirmToggle.addEventListener("change", syncConfirm); syncConfirm();
    const toolSel = document.getElementById("job-tool");
    const newTool = document.getElementById("job-newtool");
    const recordHint = document.getElementById("job-recordhint");
    const argsWrap = document.getElementById("job-args-wrap");
    const syncTool = () => {
      newTool.classList.toggle("hidden", toolSel.value !== "__new__");
      recordHint.classList.toggle("hidden", toolSel.value !== "__record__");
      argsWrap.classList.toggle("hidden", !toolSel.value);
    };
    toolSel.addEventListener("change", syncTool); syncTool();
    document.getElementById("job-cancel").addEventListener("click", closeModal);

    document.getElementById("job-save").addEventListener("click", async () => {
      const err = document.getElementById("job-err");
      const btn = document.getElementById("job-save");
      const name = slugify(document.getElementById("job-name").value);
      const intents = document.getElementById("job-intents").value.split(",").map((s) => s.trim()).filter(Boolean);
      const slots = readSlots();
      err.textContent = "";
      if (!name) return (err.textContent = "Give this job a name.");
      if (!intents.length) return (err.textContent = "Add at least one thing a caller might say to start it.");
      if (!slots.length) return (err.textContent = "Add at least one piece of information to collect.");
      const missingQ = slots.find((s) => BUILTIN_TYPES.indexOf(s.type) < 0 && !Object.keys(s.question || {}).length);
      if (missingQ) return (err.textContent = 'Write the question for "' + missingQ.name + '".');
      const optionless = slots.find((s) => s.type === "choice" && !Object.keys(s.options || {}).length);
      if (optionless) return (err.textContent = 'List the options for "' + optionless.name + '".');
      const unfillable = slots.find((s) => !s.required && BUILTIN_TYPES.indexOf(s.type) < 0 && s.type !== "choice");
      if (unfillable) return (err.textContent = '"' + unfillable.name + '" is optional, so it is never asked for and can never be filled. Make it required or remove it.');

      btn.disabled = true; btn.textContent = "Saving…";
      try {
        let toolName = toolSel.value.startsWith("__") ? "" : toolSel.value;
        if (toolSel.value === "__record__") {
          const tn = slugify(name) + "_record";
          const existing = (tools || []).find((t) => t.name === tn);
          if (existing) {
            toolName = existing.name;
          } else {
            const created = await api("/v1/tools", { method: "POST", body: {
              name: tn, kind: "record", description: humanise(name) + " — kept in VoiceOps",
              input_schema: { required: [] }, timeout_ms: 2000, cost_inr: 0, config: { kind: slugify(name) } } });
            toolName = created.name;
          }
        }
        if (toolSel.value === "__new__") {
          const tn = slugify(document.getElementById("nt-name").value);
          const url = document.getElementById("nt-url").value.trim();
          if (!tn || !url) throw new Error("The new webhook needs a name and a URL.");
          const config = { url };
          const secret = document.getElementById("nt-secret").value.trim();
          const map = document.getElementById("nt-map").value.trim();
          if (secret) config.secret = secret;
          if (map) config.response_map = map;
          const created = await api("/v1/tools", { method: "POST", body: {
            name: tn, kind: "webhook", description: "Called by the " + humanise(name) + " job",
            input_schema: { required: [] }, timeout_ms: 2000, cost_inr: 0.2, config } });
          toolName = created.name;
        }
        const next = { name, intents, slots, confirm_before_action: document.getElementById("job-confirm-on").checked };
        const confirmText = readLangFields("job-confirm");
        if (next.confirm_before_action && Object.keys(confirmText).length) next.confirm = confirmText;
        const successText = readLangFields("job-success");
        if (Object.keys(successText).length) next.success = successText;
        if (toolName) {
          const args = readArgs();
          next.action = Object.keys(args).length ? { tool: toolName, args } : { tool: toolName };
        }
        const workflow = Object.assign({}, (cfg && cfg.workflow) || {});
        const goals = (Array.isArray(workflow.goals) ? workflow.goals : [])
          .filter((g) => g.name !== name && g.name !== originalName);
        goals.push(next);
        workflow.goals = goals;
        await saveWorkflow(d, cfg, workflow, toolName);
        // Keep the analytics goal list in step so completion shows up per job.
        api("/v1/goals", { method: "POST", body: { agent_id: d.agent_id, name, description: intents.join(", ") } }).catch(() => {});
        closeModal();
        toast("Saved. Your next call uses it.");
        renderGoalsTab(d, c);
      } catch (e) {
        btn.disabled = false; btn.textContent = "Save job";
        err.textContent = e.message || "Could not save this job.";
      }
    });
  }

  // ---- Agent > Knowledge tab -----------------------------------------------
  // Full attach/detach/view UI — replaces the old renderLinkTab navigation stub.
  async function renderAgentKnowledgeTab(d, c) {
    c.innerHTML = '<div class="text-[13px] text-on-surface-variant p-1">Loading\u2026</div>';

    let cfg = {}, kbs = [], docs = [];
    try { cfg = await api("/v1/agents/" + d.agent_id + "/config"); } catch (e) { cfg = {}; }
    try { kbs = await api("/v1/knowledge-bases"); } catch (e) { kbs = []; }
    cfg = cfg || {}; kbs = kbs || [];

    const connectedId = cfg.knowledge_base_id || "";
    const connectedKb = kbs.find((k) => k.id === connectedId) || null;

    if (connectedId && connectedKb) {
      try { docs = await api("/v1/knowledge-bases/" + connectedId + "/documents"); } catch (e) { docs = []; }
    }

    const STATUS_DOT = { ready: "#006a61", indexing: "#4f46e5", pending: "#b45309", error: "#ba1a1a" };
    const STATUS_LBL = { ready: "Ready", indexing: "Indexing\u2026", pending: "Pending", error: "Error" };

    function renderDocRow(doc) {
      const dot = STATUS_DOT[doc.status] || STATUS_DOT.pending;
      const lbl = STATUS_LBL[doc.status] || "Pending";
      const cat = doc.category ? '<span class="ml-1.5 text-[10px] px-1.5 py-0.5 rounded-full bg-surface-container text-on-surface-variant/60 font-medium uppercase tracking-wide">' + esc(doc.category) + "</span>" : "";
      return '<div class="flex items-center justify-between py-2 border-b border-outline-variant/10 last:border-0">' +
        '<div class="flex items-center gap-2.5 min-w-0">' +
        '<span style="width:7px;height:7px;border-radius:9999px;background:' + dot + ';flex-shrink:0"></span>' +
        '<span class="text-[13px] font-medium truncate text-on-surface">' + esc(doc.title) + "</span>" + cat + "</div>" +
        '<span class="text-[12px] text-on-surface-variant/60 shrink-0 ml-3">' + lbl +
        (doc.chunk_count ? " \u00b7 " + doc.chunk_count + " chunks" : "") + "</span>" +
        "</div>";
    }

    const kbOpts = kbs.map((kb) =>
      '<option value="' + esc(kb.id) + '"' + (kb.id === connectedId ? " selected" : "") + ">" + esc(kb.name) + "</option>"
    ).join("");

    async function saveKb(kbId) {
      try {
        await api("/v1/agents/" + d.agent_id + "/config", { method: "PUT", body: Object.assign({}, cfg, { knowledge_base_id: kbId || null }) });
        toast(kbId ? "Knowledge base connected" : "Knowledge base removed");
        renderAgentKnowledgeTab(d, c);
      } catch (e) { toast(e.message, "error"); }
    }

    if (!connectedId || !connectedKb) {
      // ── Not connected state ────────────────────────────────────────────────
      c.innerHTML =
        '<div class="max-w-xl">' +
        '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm">' +
          '<div class="flex items-start gap-4">' +
            '<div class="w-10 h-10 rounded-xl bg-surface-container flex items-center justify-center shrink-0">' +
              '<span class="material-symbols-outlined text-on-surface-variant/50 text-[22px]">menu_book</span>' +
            '</div>' +
            '<div class="flex-1 min-w-0">' +
              '<div class="font-semibold text-on-surface mb-0.5">No knowledge base connected</div>' +
              '<p class="text-[13px] text-on-surface-variant mb-4">Connect a knowledge base so this agent can answer questions about hours, services, pricing, and policies accurately — without guessing.</p>' +
              (kbs.length
                ? '<div class="flex items-center gap-2">' +
                  '<select id="akt_kb_pick" class="' + C.input + ' text-[13px] py-1.5 flex-1 max-w-[280px]">' +
                    '<option value="">Choose a knowledge base\u2026</option>' + kbOpts +
                  '</select>' +
                  '<button id="akt_connect" class="' + C.btn + ' py-1.5 px-3 text-[13px]">Connect</button>' +
                '</div>' +
                '<div class="mt-3"><a href="#/knowledge" class="text-[12px] text-primary-container hover:underline">Manage knowledge bases \u2192</a></div>'
                : '<div class="flex items-center gap-3">' +
                  '<a href="#/knowledge" class="' + C.btn + ' text-[13px] py-1.5">Create knowledge base</a>' +
                  '<span class="text-[12px] text-on-surface-variant/60">No knowledge bases exist yet.</span>' +
                '</div>') +
            "</div>" +
          "</div>" +
        "</div>" +
        "</div>";

      const btn = document.getElementById("akt_connect");
      if (btn) {
        btn.addEventListener("click", async () => {
          const sel = document.getElementById("akt_kb_pick");
          const val = sel ? sel.value : "";
          if (!val) return toast("Choose a knowledge base first", "error");
          btn.disabled = true; btn.textContent = "Connecting\u2026";
          await saveKb(val);
        });
      }
      return;
    }

    // ── Connected state ───────────────────────────────────────────────────────
    const totalChunks = docs.reduce((n, doc) => n + (doc.chunk_count || 0), 0);
    const hasError = docs.some((doc) => doc.status === "error");
    const allReady = docs.length > 0 && docs.every((doc) => doc.status === "ready");
    const healthDot = hasError ? "#ba1a1a" : allReady ? "#006a61" : "#4f46e5";
    const healthLbl = hasError ? "Some documents have errors" : allReady ? "All documents indexed and ready" : docs.some((doc) => doc.status === "indexing") ? "Indexing\u2026" : "Pending";

    c.innerHTML =
      '<div class="max-w-2xl space-y-4">' +

      // ── KB identity card ──────────────────────────────────────────────────
      '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl shadow-sm overflow-hidden">' +
        '<div class="px-5 py-4 flex items-start justify-between gap-4">' +
          '<div class="flex items-start gap-3 min-w-0">' +
            '<div class="w-9 h-9 rounded-xl bg-primary-container/10 flex items-center justify-center shrink-0 mt-0.5">' +
              '<span class="material-symbols-outlined text-primary-container text-[18px]" style="font-variation-settings:\'FILL\' 1">menu_book</span>' +
            '</div>' +
            '<div class="min-w-0">' +
              '<div class="font-semibold text-[15px] text-on-surface">' + esc(connectedKb.name) + "</div>" +
              '<div class="flex items-center gap-2 mt-0.5">' +
                '<span style="width:6px;height:6px;border-radius:9999px;background:' + healthDot + '"></span>' +
                '<span class="text-[12px] text-on-surface-variant">' + esc(healthLbl) + "</span>" +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="flex items-center gap-2 shrink-0">' +
            '<button id="akt_test_btn" class="' + C.ghost + ' text-[13px] py-1.5 px-3 flex items-center gap-1.5">' +
              '<span class="material-symbols-outlined text-[15px]">search</span>Test retrieval' +
            "</button>" +
            '<button id="akt_remove" class="text-[12px] text-error hover:underline px-1">Disconnect</button>' +
          "</div>" +
        "</div>" +
        '<div class="flex items-center gap-5 px-5 py-2.5 bg-surface-container/30 border-t border-outline-variant/10">' +
          '<span class="text-[12px] text-on-surface-variant"><span class="font-semibold text-on-surface">' + docs.length + '</span> documents</span>' +
          '<span class="text-[12px] text-on-surface-variant"><span class="font-semibold text-on-surface">' + totalChunks + '</span> indexed chunks</span>' +
          '<a href="#/knowledge" class="text-[12px] text-primary-container hover:underline ml-auto">Add content \u2192</a>' +
        "</div>" +
      "</div>" +

      // ── Document list ─────────────────────────────────────────────────────
      (docs.length
        ? '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl shadow-sm px-4 py-3">' +
          '<div class="text-[11px] font-semibold uppercase tracking-widest text-on-surface-variant/50 mb-2">Documents</div>' +
          docs.map(renderDocRow).join("") +
          "</div>"
        : '<div class="bg-surface-container-lowest border border-dashed border-outline-variant/30 rounded-2xl p-5 text-center">' +
          '<span class="material-symbols-outlined text-[24px] text-on-surface-variant/30 mb-1 block">note_add</span>' +
          '<p class="text-[13px] text-on-surface-variant">No documents yet. <a href="#/knowledge" class="text-primary-container hover:underline">Add content</a> to this knowledge base.</p>' +
          "</div>") +

      // ── Change connection ─────────────────────────────────────────────────
      (kbs.length > 1
        ? '<details class="group">' +
          '<summary class="text-[12px] text-on-surface-variant/60 hover:text-on-surface-variant cursor-pointer select-none list-none flex items-center gap-1">' +
            '<span class="material-symbols-outlined text-[14px] transition-transform group-open:rotate-90">chevron_right</span>' +
            "Switch to a different knowledge base" +
          "</summary>" +
          '<div class="mt-2 flex items-center gap-2 pl-5">' +
            '<select id="akt_kb_switch" class="' + C.input + ' text-[13px] py-1.5 flex-1 max-w-[280px]">' +
              kbs.filter((k) => k.id !== connectedId).map((kb) =>
                '<option value="' + esc(kb.id) + '">' + esc(kb.name) + "</option>"
              ).join("") +
            '</select>' +
            '<button id="akt_switch_btn" class="' + C.btn + ' py-1.5 px-3 text-[13px]">Switch</button>' +
          "</div>" +
          "</details>"
        : "") +

      "</div>";

    // Bind remove
    document.getElementById("akt_remove").addEventListener("click", async () => {
      if (!confirm("Remove this knowledge base from the agent? The agent will stop using it on calls.")) return;
      await saveKb("");
    });

    // Bind switch
    const switchBtn = document.getElementById("akt_switch_btn");
    if (switchBtn) {
      switchBtn.addEventListener("click", async () => {
        const sel = document.getElementById("akt_kb_switch");
        const val = sel ? sel.value : "";
        if (!val) return;
        switchBtn.disabled = true; switchBtn.textContent = "Switching\u2026";
        await saveKb(val);
      });
    }

    // Bind test retrieval — inline mini test
    document.getElementById("akt_test_btn").addEventListener("click", () => {
      modal("\ud83d\udd0d Test retrieval: " + connectedKb.name,
        '<p class="text-sm text-on-surface-variant mb-4">Ask a question as a caller would. See which passage the agent would use to answer.</p>' +
        '<div class="flex gap-2 mb-4">' +
          '<input id="akt_tq" class="' + C.input + ' flex-1 text-sm" placeholder="e.g. what are your opening hours?"/>' +
          '<button id="akt_tgo" class="' + C.btn + '">Ask</button>' +
        "</div>" +
        '<div id="akt_tres" class="space-y-2"></div>');

      async function runTest() {
        const q = (document.getElementById("akt_tq") || {}).value || "";
        if (!q.trim()) return;
        const res = document.getElementById("akt_tres");
        if (res) res.innerHTML = '<div class="text-sm text-on-surface-variant">Searching\u2026</div>';
        try {
          const hits = await api("/v1/knowledge-bases/" + connectedId + "/search", { method: "POST", body: { query: q.trim(), top_k: 3 } });
          if (!res) return;
          if (!hits || !hits.length) {
            res.innerHTML = '<div class="text-sm text-on-surface-variant/60 py-2 text-center">No relevant content found. Try rephrasing or add more documents.</div>';
            return;
          }
          res.innerHTML = hits.map((h) =>
            '<div class="rounded-xl border border-outline-variant/30 p-3.5 bg-surface-container/20">' +
              '<div class="text-[13px] text-on-surface">' + esc(h.content) + "</div>" +
              '<div class="flex items-center gap-2 mt-2">' +
                '<div class="h-1 flex-1 rounded-full bg-surface-container overflow-hidden">' +
                  '<div style="width:' + Math.round(h.score * 100) + '%;height:100%;background:' + (h.score > 0.7 ? "#006a61" : h.score > 0.4 ? "#b45309" : "#c7c4d8") + '"></div>' +
                "</div>" +
                '<span class="text-[11px] text-on-surface-variant/60 shrink-0">' + Math.round(h.score * 100) + "% match</span>" +
              "</div>" +
            "</div>"
          ).join("");
        } catch (e) {
          if (res) res.innerHTML = '<div class="text-sm text-error">' + esc(e.message) + "</div>";
        }
      }

      bind("akt_tgo", "click", runTest);
      const iq = document.getElementById("akt_tq");
      if (iq) iq.addEventListener("keydown", (e) => { if (e.key === "Enter") runTest(); });
    });
  }

  function renderLinkTab(c, title, ic, blurb, href) {
    c.innerHTML = '<div class="' + C.card + ' text-center py-10">' +
      '<div class="text-on-surface-variant mb-2">' + icon(ic, 36) + "</div>" +
      '<div class="font-medium">' + esc(title) + "</div>" +
      '<p class="text-sm text-on-surface-variant mt-1 mb-4 max-w-md mx-auto">' + esc(blurb) + "</p>" +
      '<a href="' + href + '" class="' + C.btn + ' mx-auto">Manage ' + esc(title) + "</a></div>";
  }

  function renderCallsTab(d, c) {
    const calls = d.recent_calls || [];
    const totalCalls = d.performance ? d.performance.calls : calls.length;
    const successful = calls.filter((x) => x.outcome === "Completed").length;

    // Summary strip.
    const strip = totalCalls > 0
      ? '<div class="flex flex-wrap gap-4 mb-5">' +
        summaryTile(totalCalls, "Total calls") + summaryTile(successful, "Successful") +
        summaryTile(d.performance ? (d.performance.containment_rate + "%") : "--", "AI containment") +
        summaryTile(d.performance ? (money(d.performance.cost_per_minute) || "--") : "--", "Avg cost/min") +
        "</div>" : "";

    // Table.
    const th = (t, extra) => '<th class="px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-on-surface-variant ' + (extra || "text-left") + '">' + t + "</th>";
    const rows = calls.map((x) => {
      const [ic, cls] = OUTCOME_ICON[x.outcome] || ["•", ""];
      return '<tr class="border-b border-outline-variant/20 hover:bg-surface-container/30 transition-colors last:border-0">' +
        '<td class="px-4 py-3 text-sm font-medium">' + esc(x.caller) + "</td>" +
        '<td class="px-4 py-3 text-sm text-on-surface-variant">' + esc(x.goal || "--") + "</td>" +
        '<td class="px-4 py-3 text-sm"><span class="' + cls + '">' + ic + " " + esc(x.outcome) + "</span></td>" +
        '<td class="px-4 py-3 text-sm">' + fmtDur(x.duration_ms) + "</td>" +
        '<td class="px-4 py-3 text-sm">' + (x.cost == null ? "--" : "₹" + x.cost) + "</td>" +
        '<td class="px-4 py-3 text-xs text-on-surface-variant">' + fmtDate(x.time) + "</td>" +
        '<td class="px-4 py-3 text-right"><a href="#/calls/' + esc(x.id) + '" class="' + outBtn + ' text-xs">View</a></td>' +
        "</tr>";
    }).join("");

    const empty = '<div class="text-center py-16">' +
      '<div class="text-primary-container mb-3">' + icon("call", 36) + "</div>" +
      '<div class="text-sm font-medium">No calls yet</div>' +
      '<p class="text-xs text-on-surface-variant mt-1">Calls handled by this agent will appear here.</p></div>';

    c.innerHTML = strip +
      '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="px-5 py-4 border-b border-outline-variant/30 flex items-center justify-between">' +
      '<div class="font-medium">Calls</div>' +
      (totalCalls ? '<div class="text-sm text-on-surface-variant">' + totalCalls + " total</div>" : "") + "</div>" +
      (calls.length ? '<div class="overflow-x-auto"><table class="w-full">' +
        '<thead class="bg-surface-container/30"><tr>' +
        [["Caller"], ["Goal"], ["Outcome"], ["Duration"], ["Cost"], ["Time"], ["", "text-right"]].map(([h, x]) => th(h, x)).join("") +
        "</tr></thead><tbody>" + rows + "</tbody></table></div>" +
        '<div class="px-4 py-3 border-t border-outline-variant/20 text-xs text-on-surface-variant">' +
        calls.length + " of " + totalCalls + " shown</div>"
        : empty) + "</div>";
  }

  function summaryTile(val, label) {
    return '<div class="flex flex-col gap-0.5"><div class="text-xl font-semibold">' + esc(val) + "</div>" +
      '<div class="text-xs text-on-surface-variant">' + esc(label) + "</div></div>";
  }

  async function renderAnalyticsTab(d, c) {
    c.innerHTML = '<div class="text-on-surface-variant">Loading technical metrics…</div>';
    let ov = {}, rt = {};
    try { ov = await api("/v1/analytics/overview"); } catch (e) {}
    try { rt = await api("/v1/analytics/routing"); } catch (e) {}
    c.innerHTML = '<p class="text-sm text-on-surface-variant mb-4">Technical performance (workspace-wide). Per-agent latency breakdowns arrive with deeper analytics.</p>' +
      '<div class="grid grid-cols-2 lg:grid-cols-4 gap-4">' +
      metric("TTFA p50", (ov.ttfa_ms_p50 || 0) + " ms") + metric("TTFA p95", (ov.ttfa_ms_p95 || 0) + " ms") +
      metric("LLM skipped", (rt.llm_skip_pct || 0) + "%", (rt.total_turns || 0) + " turns") +
      metric("Fallback turns", rt.fallback_turns || 0) + "</div>";
  }

  /* ---------- Deploy + Test modals ---------- */
  async function deployPanel(d) {
    let numbers = [];
    try { numbers = await api("/v1/phone-numbers"); } catch (e) {}
    const opts = (numbers || []).map((n) => '<option value="' + esc(n.id) + '">' + esc(n.number) + " (" + esc(n.status) + ")</option>").join("");
    modal("Deploy " + d.name, "Bind a phone number and activate this agent.",
      opts ? '<label class="' + C.label + '">Phone number</label><select id="dp_num" class="' + C.input + '">' + opts + "</select>" +
        '<button id="dp_go" class="' + C.btn + ' mt-4">Deploy agent</button>'
        : '<p class="text-sm">No phone numbers yet. <a href="#/numbers" class="text-primary-container hover:underline">Provision one</a> first.</p>');
    bind("dp_go", "click", async () => {
      try { const r = await api("/v1/agents/" + d.agent_id + "/deploy", { method: "POST", body: { phone_number_id: document.getElementById("dp_num").value } });
        closeModal(); toast("Deployed v" + r.version); agentDetail(d.agent_id, "overview"); }
      catch (e) { toast(e.message, "error"); }
    });
  }

  async function testModal(d) {
    // Build the modal shell — results injected after Run is clicked
    closeModal();
    const wrap = document.createElement("div");
    wrap.id = "vo-modal";
    wrap.className = "fixed inset-0 z-40 flex items-start justify-center bg-black/30 p-6 overflow-auto";
    wrap.innerHTML =
      '<div class="bg-surface-container-lowest rounded-2xl shadow-xl w-full max-w-lg mt-16 overflow-hidden">' +
        // Header
        '<div class="flex items-start justify-between px-6 pt-6 pb-4 border-b border-outline-variant/20">' +
          '<div>' +
            '<div class="flex items-center gap-2.5 mb-1">' +
              '<div class="w-8 h-8 rounded-xl bg-primary-container/10 flex items-center justify-center shrink-0">' +
                '<span class="material-symbols-outlined text-primary-container text-[18px]">checklist</span>' +
              '</div>' +
              '<h2 class="text-base font-semibold text-on-surface">Configuration check</h2>' +
            '</div>' +
            '<p class="text-[13px] text-on-surface-variant ml-[44px]">Verifies that this agent\'s tools and knowledge are responding correctly.</p>' +
          '</div>' +
          '<button id="vo-modal-x" class="text-on-surface-variant/50 hover:text-on-surface transition-colors ml-4 mt-0.5">' +
            '<span class="material-symbols-outlined text-[20px]">close</span>' +
          '</button>' +
        '</div>' +
        // Body
        '<div class="px-6 py-5">' +
          '<div id="test_out" class="mb-5 min-h-[40px]">' +
            '<p class="text-[13px] text-on-surface-variant/60 text-center py-4">Click Run check to verify your configuration.</p>' +
          '</div>' +
          '<button id="test_run" class="' + C.btn + ' w-full justify-center gap-2 py-2.5">' +
            '<span class="material-symbols-outlined text-[16px]">play_circle</span>Run check' +
          '</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(wrap);
    document.getElementById("vo-modal-x").addEventListener("click", closeModal);
    wrap.addEventListener("click", (e) => { if (e.target === wrap) closeModal(); });

    bind("test_run", "click", async () => {
      const out = document.getElementById("test_out");
      const runBtn = document.getElementById("test_run");

      // Loading state
      out.innerHTML =
        '<div class="flex items-center justify-center gap-2 py-6 text-[13px] text-on-surface-variant">' +
        '<span class="material-symbols-outlined text-[18px] animate-spin">progress_activity</span>Running checks\u2026</div>';
      runBtn.disabled = true;
      runBtn.innerHTML = '<span class="material-symbols-outlined text-[16px]">progress_activity</span>Running\u2026';

      let tools = [], kbs = [];
      try { tools = await api("/v1/tools"); } catch (e) {}
      try { kbs = await api("/v1/knowledge-bases"); } catch (e) {}

      if (!tools.length && !kbs.length) {
        out.innerHTML =
          '<div class="rounded-xl bg-surface-container border border-outline-variant/30 px-4 py-4 text-center">' +
          '<span class="material-symbols-outlined text-[24px] text-on-surface-variant/40 mb-2 block">build</span>' +
          '<p class="text-sm font-medium text-on-surface-variant">Nothing to test yet</p>' +
          '<p class="text-[12px] text-on-surface-variant/60 mt-0.5">Add tools or a knowledge base in the Configure tab first.</p>' +
          '</div>';
        runBtn.disabled = false;
        runBtn.innerHTML = '<span class="material-symbols-outlined text-[16px]">play_circle</span>Run check';
        return;
      }

      // Run all checks and collect results
      const results = [];

      for (const t of tools) {
        try {
          const r = await api("/v1/tools/" + t.id + "/test", { method: "POST", body: { arguments: {} } });
          // "missing_arguments" means the tool handler is reachable but needs caller input — that is CORRECT
          const isMissingArgs = r.error && r.error.includes("missing_arguments");
          const ok = r.status === "succeeded" || isMissingArgs;
          const label = esc(t.name.replace(/_/g, " "));
          const detail = isMissingArgs
            ? "Ready \u2014 needs caller input"
            : (r.status === "succeeded" ? "Responding correctly" : ("Error: " + esc(r.error || r.status)));
          results.push({ kind: "tool", ok, label, detail });
        } catch (e) {
          results.push({ kind: "tool", ok: false, label: esc(t.name.replace(/_/g, " ")), detail: "Unreachable" });
        }
      }

      for (const kb of kbs) {
        try {
          const hits = await api("/v1/knowledge-bases/" + kb.id + "/search", { method: "POST", body: { query: "opening hours", top_k: 2 } });
          results.push({ kind: "kb", ok: true, label: esc(kb.name), detail: hits.length + " result" + (hits.length === 1 ? "" : "s") + " for sample query" });
        } catch (e) {
          results.push({ kind: "kb", ok: false, label: esc(kb.name), detail: "Search failed" });
        }
      }

      const passed = results.filter((r) => r.ok).length;
      const total  = results.length;
      const allOk  = passed === total;

      // Render results
      const toolResults = results.filter((r) => r.kind === "tool");
      const kbResults   = results.filter((r) => r.kind === "kb");

      const resultRow = (r) =>
        '<div class="flex items-start gap-3 py-2.5 border-b border-outline-variant/10 last:border-0">' +
          '<div class="w-6 h-6 rounded-full flex items-center justify-center shrink-0 mt-0.5 ' +
          (r.ok ? "bg-secondary/10" : "bg-error/10") + '">' +
            '<span class="material-symbols-outlined text-[13px] ' + (r.ok ? "text-secondary" : "text-error") + '">' +
            (r.ok ? "check" : "close") + "</span></div>" +
          '<div class="min-w-0">' +
            '<div class="text-sm font-medium text-on-surface capitalize">' + r.label + "</div>" +
            '<div class="text-[12px] text-on-surface-variant/70">' + r.detail + "</div>" +
          '</div>' +
        '</div>';

      const sectionHead = (ic, label, count) =>
        '<div class="flex items-center gap-2 mb-2">' +
          '<span class="material-symbols-outlined text-[15px] text-on-surface-variant/50">' + ic + "</span>" +
          '<span class="text-[11px] font-semibold uppercase tracking-widest text-on-surface-variant/50">' + esc(label) + "</span>" +
          '<span class="text-[11px] text-on-surface-variant/40">' + count + "</span>" +
        '</div>';

      let html = "";

      if (toolResults.length) {
        html += '<div class="mb-4">' + sectionHead("build", "Tools", toolResults.length) +
          '<div class="bg-surface-container/40 rounded-xl px-3 py-0">' +
          toolResults.map(resultRow).join("") + "</div></div>";
      }
      if (kbResults.length) {
        html += '<div class="mb-4">' + sectionHead("menu_book", "Knowledge", kbResults.length) +
          '<div class="bg-surface-container/40 rounded-xl px-3 py-0">' +
          kbResults.map(resultRow).join("") + "</div></div>";
      }

      // Summary bar
      html += '<div class="flex items-center gap-3 pt-1">' +
        '<div class="flex items-center gap-1.5 ' + (allOk ? "text-secondary" : "text-[#b45309]") + '">' +
          '<span class="material-symbols-outlined text-[16px]">' + (allOk ? "check_circle" : "warning_amber") + "</span>" +
          '<span class="text-[13px] font-medium">' + passed + "/" + total + " checks passed</span>" +
        '</div>' +
        (allOk ? '<span class="text-[12px] text-on-surface-variant/60">Configuration looks good.</span>' :
                 '<span class="text-[12px] text-on-surface-variant/60">Review any failed items above.</span>') +
      '</div>';

      out.innerHTML = html;

      // Reset button
      runBtn.disabled = false;
      runBtn.innerHTML = '<span class="material-symbols-outlined text-[16px]">refresh</span>Run again';
    });
  }

  /* ---------- modal primitive ---------- */
  function modal(title, subtitle, bodyHtml) {
    closeModal();
    const wrap = document.createElement("div");
    wrap.id = "vo-modal";
    wrap.className = "fixed inset-0 z-40 flex items-start justify-center bg-black/30 p-6 overflow-auto";
    wrap.innerHTML = '<div class="bg-surface-container-lowest rounded-xl shadow-xl w-full max-w-3xl mt-10 p-6">' +
      '<div class="flex items-start justify-between mb-1"><h2 class="text-xl font-semibold">' + esc(title) + "</h2>" +
      '<button id="vo-modal-x" class="text-on-surface-variant hover:text-on-surface">' + icon("close", 22) + "</button></div>" +
      '<p class="text-on-surface-variant mb-4">' + esc(subtitle) + "</p>" + bodyHtml + "</div>";
    document.body.appendChild(wrap);
    document.getElementById("vo-modal-x").addEventListener("click", closeModal);
    wrap.addEventListener("click", (e) => { if (e.target === wrap) closeModal(); });
  }
  function closeModal() { const m = document.getElementById("vo-modal"); if (m) m.remove(); }
})();

/* ---- Requests: what callers asked for ------------------------------------ */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, fmtDate, icon } = V;

  const KINDS = {
    order: ["Order", "#7c3aed"], ticket: ["Ticket", "#b45309"], lead: ["Lead", "#0369a1"],
    callback: ["Callback", "#0f766e"], request: ["Request", "#6b7280"],
  };
  const state = { status: "new", kind: "" };

  views.requests = async function () {
    app().innerHTML = layout("requests", pageHeader("Requests",
      '<a href="#/calls" class="' + C.ghost + '">' + icon("call", 17) + "Calls</a>") +
      '<div id="rq" class="text-on-surface-variant">Loading…</div>');
    await render();
  };

  async function render() {
    const host = document.getElementById("rq");
    if (!host) return;
    let rows = [];
    try {
      const q = [state.status ? "status=" + state.status : "", state.kind ? "kind=" + state.kind : ""]
        .filter(Boolean).join("&");
      rows = await api("/v1/requests" + (q ? "?" + q : ""));
    } catch (e) { host.innerHTML = '<div class="text-sm text-error">' + esc(e.message) + "</div>"; return; }

    const chip = (label, on, attr, value) =>
      '<button data-f="' + attr + '" data-v="' + esc(value) + '" class="rq-filter px-3 py-1.5 rounded-full text-xs font-medium transition-colors ' +
      (on ? "bg-primary-container text-on-primary" : "bg-surface-container text-on-surface-variant hover:text-on-surface") +
      '">' + esc(label) + "</button>";

    const filters = '<div class="flex flex-wrap items-center gap-2 mb-5">' +
      chip("Open", state.status === "new", "status", "new") +
      chip("Done", state.status === "done", "status", "done") +
      chip("All", state.status === "", "status", "") +
      '<span class="w-px h-5 bg-outline-variant/40 mx-1"></span>' +
      chip("Every kind", state.kind === "", "kind", "") +
      Object.keys(KINDS).slice(0, 4).map((k) => chip(KINDS[k][0] + "s", state.kind === k, "kind", k)).join("") +
      "</div>";

    const list = rows.length ? rows.map((r) => {
      const [label, color] = KINDS[r.kind] || [r.kind, "#6b7280"];
      const detail = Object.keys(r.details || {}).map((k) =>
        '<div class="flex gap-2 text-xs"><span class="text-on-surface-variant/80 w-28 shrink-0">' +
        esc(k.replace(/_/g, " ")) + '</span><span class="text-on-surface">' + esc(String(r.details[k])) + "</span></div>").join("");
      return '<div class="' + C.card + ' p-5 mb-3">' +
        '<div class="flex items-start justify-between gap-4">' +
        '<div class="min-w-0"><div class="flex items-center gap-2 flex-wrap">' +
        '<span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium" ' +
        'style="background:' + color + '1a;color:' + color + '">' + esc(label) + "</span>" +
        '<span class="font-semibold text-sm tabular-nums">' + esc(r.reference) + "</span>" +
        (r.status === "done" ? '<span class="' + C.pill + '">Done</span>' : "") + "</div>" +
        '<div class="text-sm text-on-surface mt-1.5">' + esc(r.summary || "") + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-1">' + fmtDate(r.created_at) +
        (r.contact ? " · " + esc(r.contact) : "") +
        (r.call_id ? ' · <a href="#/calls/' + esc(r.call_id) + '" class="text-primary-container hover:underline">the call</a>' : "") +
        "</div></div>" +
        '<button class="rq-done shrink-0 ' + C.ghost + ' text-xs" data-id="' + esc(r.id) + '" data-to="' +
        (r.status === "done" ? "new" : "done") + '">' + icon(r.status === "done" ? "undo" : "check", 14) +
        (r.status === "done" ? "Reopen" : "Mark done") + "</button></div>" +
        (detail ? '<div class="mt-3 pt-3 border-t border-outline-variant/20 space-y-1">' + detail + "</div>" : "") +
        "</div>";
    }).join("") :
      '<div class="' + C.card + ' text-center py-12"><div class="text-on-surface-variant">' + icon("inbox", 30) + "</div>" +
      '<div class="font-medium mt-2">Nothing here yet</div>' +
      '<p class="text-sm text-on-surface-variant mt-1 max-w-md mx-auto">Orders, tickets and leads your agent takes on a call ' +
      'show up here — with everything the caller said, and a reference the agent read back to them.</p>' +
      '<a href="#/agents" class="' + C.ghost + ' mt-4 inline-flex">' + icon("smart_toy", 16) + "Give an agent a job</a></div>";

    host.innerHTML = filters + list;
    document.querySelectorAll(".rq-filter").forEach((b) => b.addEventListener("click", () => {
      state[b.dataset.f] = b.dataset.v;
      render();
    }));
    document.querySelectorAll(".rq-done").forEach((b) => b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await api("/v1/requests/" + b.dataset.id, { method: "PATCH", body: { status: b.dataset.to } });
        render();
      } catch (e) { toast(e.message, "error"); b.disabled = false; }
    }));
  }
})();

/* ---- Phone numbers ------------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, fmtDate, icon } = V;

  const PROVIDERS = [
    ["exotel", "Exotel"], ["twilio", "Twilio"], ["plivo", "Plivo"], ["knowlarity", "Knowlarity"],
    ["sip", "Our own SIP trunk"], ["mock", "Mock (for testing only)"],
  ];
  const providerLabel = (id) => (PROVIDERS.find((p) => p[0] === id) || [id, id])[1];
  // A number people can read back over the phone: Indian mobiles group 5+5 (+91 98480 12345),
  // landlines keep their STD code (+91 11 4000 0000).
  function prettyNumber(raw) {
    const n = String(raw || "").replace(/\s+/g, "");
    const m = /^\+91(\d{10})$/.exec(n);
    if (m) {
      const d = m[1];
      return /^[6-9]/.test(d)
        ? "+91 " + d.slice(0, 5) + " " + d.slice(5)
        : "+91 " + d.slice(0, 2) + " " + d.slice(2, 6) + " " + d.slice(6);
    }
    // Other countries: leave E.164 alone rather than guess where the country code ends.
    return n || "—";
  }

  // What a number is actually doing right now, which is not always what its status column says:
  // a number attached to a paused agent is provisioned, assigned — and still not answering.
  function health(number, agentsById) {
    if (number.status === "released") {
      return { key: "released", colour: "#777587", label: "Released",
               note: "Out of service. Calls to it are no longer answered." };
    }
    const agent = number.agent_id ? agentsById[number.agent_id] : null;
    if (!agent) {
      return { key: "unrouted", colour: "#b45309", label: "Not answering",
               note: "No agent behind this number yet. Choose one and calls will be answered." };
    }
    if ((agent.status || "").toLowerCase() !== "active") {
      return { key: "paused", colour: "#b45309", label: "Not answering",
               note: esc(agent.name) + " is " + esc(agent.status) + ", not active, so calls here go unanswered." };
    }
    return { key: "live", colour: "#006a61", label: "Answering", note: "" };
  }

  views.numbers = async function () {
    app().innerHTML = layout("numbers", '<div id="pn" class="text-sm text-on-surface-variant">Loading…</div>');
    await refresh();
  };

  async function refresh() {
    const host = document.getElementById("pn");
    if (!host) return;
    let numbers = [], agents = [];
    try {
      [numbers, agents] = await Promise.all([
        api("/v1/phone-numbers"),
        api("/v1/agents").catch(() => []),
      ]);
    } catch (e) { host.innerHTML = '<div class="text-sm text-error">' + esc(e.message) + "</div>"; return; }

    const canManage = V.can.manageAgents();
    const agentsById = {};
    (agents || []).forEach((a) => { agentsById[a.id] = a; });
    const live = (numbers || []).filter((n) => health(n, agentsById).key === "live").length;
    const inService = (numbers || []).filter((n) => n.status !== "released");

    const header =
      '<div class="flex flex-wrap items-start justify-between gap-4 mb-6">' +
      '<div><h1 class="' + C.h1 + '">Phone numbers</h1>' +
      '<p class="text-sm text-on-surface-variant mt-1">The numbers your callers dial. Each one is answered by ' +
      "one agent.</p></div>" +
      (canManage ? '<button id="pn_new" class="' + C.btn + ' shrink-0">' + icon("add", 18) + "Add a number</button>" : "") +
      "</div>";

    if (!(numbers || []).length) {
      host.innerHTML = header +
        '<div class="' + C.card + ' text-center py-14 px-6">' +
        '<div class="text-on-surface-variant">' + icon("dialpad", 32) + "</div>" +
        '<div class="font-semibold text-base mt-3">No numbers connected yet</div>' +
        '<p class="text-sm text-on-surface-variant mt-2 max-w-xl mx-auto">A phone number is how real callers reach ' +
        "your receptionist. Get one from a telephony provider (Exotel, Twilio, or your own SIP trunk), point it at " +
        "VoiceOps, then add it here and choose which agent answers it.</p>" +
        '<div class="flex items-center justify-center gap-2 mt-5">' +
        (canManage ? '<button id="pn_new_empty" class="' + C.btn + '">' + icon("add", 18) + "Add a number</button>" : "") +
        '<a href="#/demo" class="' + C.ghost + '">' + icon("mic", 17) + "Try it in the browser first</a></div>" +
        '<p class="text-xs text-on-surface-variant mt-5">No number needed to test: a demo call runs in your browser.</p>' +
        "</div>";
      bind("pn_new", "click", showAdd);
      bind("pn_new_empty", "click", showAdd);
      return;
    }

    const rows = (numbers || []).map((n) => {
      const h = health(n, agentsById);
      const agent = n.agent_id ? agentsById[n.agent_id] : null;
      const picker = canManage && n.status !== "released"
        ? '<select class="pn_assign ' + C.input + ' py-1.5 text-[13px] max-w-[15rem]" data-id="' + esc(n.id) + '">' +
          '<option value="">— nobody —</option>' +
          (agents || []).map((a) => '<option value="' + esc(a.id) + '"' + (a.id === n.agent_id ? " selected" : "") +
            ">" + esc(a.name) + (String(a.status || "").toLowerCase() === "active" ? "" : " · " + esc(a.status)) +
            "</option>").join("") + "</select>"
        : '<span class="text-sm">' + (agent ? esc(agent.name) : '<span class="text-on-surface-variant">—</span>') + "</span>";

      return "<tr>" +
        '<td class="' + C.td + '"><div class="font-medium tabular-nums text-[15px]">' + esc(prettyNumber(n.number)) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(providerLabel(n.provider)) +
        " · added " + fmtDate(n.created_at).slice(0, 10) + "</div></td>" +
        '<td class="' + C.td + '"><span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium" ' +
        'style="background:' + h.colour + '1a;color:' + h.colour + '">' +
        '<span style="width:6px;height:6px;border-radius:9999px;background:' + h.colour + '"></span>' + h.label + "</span>" +
        (h.note ? '<div class="text-xs text-on-surface-variant mt-1.5 max-w-xs">' + h.note + "</div>" : "") + "</td>" +
        '<td class="' + C.td + '">' + picker + "</td>" +
        '<td class="' + C.td + ' text-right">' +
        (canManage && n.status !== "released"
          ? '<button class="pn_release ' + C.ghost + ' text-xs hover:text-error hover:border-error/40" data-id="' +
            esc(n.id) + '" data-num="' + esc(prettyNumber(n.number)) + '">Release</button>'
          : "") + "</td></tr>";
    }).join("");

    host.innerHTML = header +
      '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="flex items-center justify-between gap-4 px-6 py-4 border-b border-outline-variant/25">' +
      '<div class="text-sm text-on-surface-variant">' + inService.length +
      (inService.length === 1 ? " number in service · " : " numbers in service · ") +
      (live ? live + " answering calls" : '<span class="text-[#b45309]">none answering calls</span>') + "</div></div>" +
      '<div class="overflow-x-auto"><table class="w-full"><thead><tr>' +
      ["Number", "Status", "Answered by", ""].map((h, i) =>
        '<th class="' + C.th + (i === 3 ? " text-right" : "") + '">' + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div></div>" +
      '<p class="text-xs text-on-surface-variant mt-3">Adding a number here tells VoiceOps to expect calls on it. ' +
      "Your provider still needs to route that number to VoiceOps.</p>";

    bind("pn_new", "click", showAdd);
    document.querySelectorAll(".pn_assign").forEach((sel) => sel.addEventListener("change", async () => {
      const agentId = sel.value;
      sel.disabled = true;
      try {
        if (agentId) {
          await api("/v1/phone-numbers/" + sel.dataset.id + "/assign?agent_id=" + encodeURIComponent(agentId), { method: "POST" });
          toast("Calls to this number now go to " + (agentsById[agentId] || {}).name);
        } else {
          await api("/v1/phone-numbers/" + sel.dataset.id + "/release", { method: "POST" });
          toast("Number taken out of service");
        }
        await refresh();
      } catch (e) { toast(e.message, "error"); sel.disabled = false; }
    }));
    document.querySelectorAll(".pn_release").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Release " + b.dataset.num + "? It stops answering calls. Past calls on it are kept.")) return;
      b.disabled = true;
      try { await api("/v1/phone-numbers/" + b.dataset.id + "/release", { method: "POST" });
        toast("Number released"); await refresh(); }
      catch (e) { toast(e.message, "error"); b.disabled = false; }
    }));
  }

  async function showAdd() {
    let agents = [];
    try { agents = await api("/v1/agents"); } catch (e) {}
    const options = (agents || []).map((a) => '<option value="' + esc(a.id) + '">' + esc(a.name) +
      (String(a.status || "").toLowerCase() === "active" ? "" : " · " + esc(a.status)) + "</option>").join("");
    const host = document.getElementById("pn");
    if (document.getElementById("pn_box")) document.getElementById("pn_box").remove();
    host.insertAdjacentHTML("afterbegin",
      '<div id="pn_box" class="' + C.card + ' mb-5">' +
      '<div class="font-semibold">Add a phone number</div>' +
      '<p class="text-sm text-on-surface-variant mt-1 mb-4">Enter the number exactly as your provider gave it, ' +
      "including the country code.</p>" +
      '<div class="grid md:grid-cols-3 gap-4">' +
      '<div><label class="' + C.label + '">Provider</label><select id="pn_prov" class="' + C.input + '">' +
      PROVIDERS.map(([id, label]) => '<option value="' + id + '">' + label + "</option>").join("") + "</select></div>" +
      '<div><label class="' + C.label + '">Number</label><input id="pn_num" class="' + C.input + '" ' +
      'placeholder="+91 11 4000 0000" autocomplete="off"/></div>' +
      '<div><label class="' + C.label + '">Answered by</label><select id="pn_agent" class="' + C.input + '">' +
      '<option value="">Choose later</option>' + options + "</select></div></div>" +
      '<div id="pn_err" class="text-error text-xs min-h-[16px] mt-2"></div>' +
      '<div class="flex gap-2 mt-2"><button id="pn_save" class="' + C.btn + '">' + icon("check", 18) + "Add number</button>" +
      '<button id="pn_cancel" class="' + C.ghost + '">Cancel</button></div></div>');

    bind("pn_cancel", "click", () => document.getElementById("pn_box").remove());
    bind("pn_save", "click", async () => {
      const err = document.getElementById("pn_err");
      const btn = document.getElementById("pn_save");
      const raw = document.getElementById("pn_num").value.replace(/[\s()-]/g, "");
      err.textContent = "";
      if (!/^\+\d{8,15}$/.test(raw)) {
        err.textContent = "Enter the number with its country code, for example +911140000000.";
        return;
      }
      btn.disabled = true;
      try {
        const created = await api("/v1/phone-numbers", { method: "POST",
          body: { provider: document.getElementById("pn_prov").value, number: raw } });
        const agentId = document.getElementById("pn_agent").value;
        if (agentId) {
          await api("/v1/phone-numbers/" + created.id + "/assign?agent_id=" + encodeURIComponent(agentId), { method: "POST" });
        }
        toast(agentId ? "Number added and answering" : "Number added — choose who answers it");
        await refresh();
      } catch (e) {
        btn.disabled = false;
        err.textContent = e.message || "Could not add this number.";
      }
    });
  }
})();

/* ---- Calls (list + detail) ---------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, fmtDur, fmtDate, icon } = V;

  // Human-readable event labels for the timeline.
  const EVT_LABEL = {
    "call.started": "Call started", "call.connected": "Call connected",
    "call.ended": "Call ended", "call.disclosure_played": "AI disclosure played",
    "tts.started": "Agent started speaking", "tts.first_audio": "First audio delivered",
    "tts.completed": "Agent finished speaking", "stt.started": "Caller started speaking",
    "stt.completed": "Caller turn transcribed", "llm.started": "AI model thinking",
    "llm.completed": "AI model responded", "intent.detected": "Intent classified",
    "memory.record": "Memory recorded", "goal.result": "Goal result",
    "human.transfer_requested": "Transfer requested", "recording.ready": "Recording ready",
    "call.transcript.ready": "Transcript ready", "call.config": "Runtime settings recorded",
    "turn.summary": "Turn timing recorded", "turn.metrics": "Pipeline measurement",
  };
  const EVT_GROUP = {
    "call.": "call", "tts.": "tts", "stt.": "stt", "llm.": "llm",
    "intent.": "routing", "memory.": "memory", "goal.": "goal",
    "human.": "transfer", "recording.": "storage",
  };
  const EVT_DOT = {
    call: "#4f46e5", tts: "#006a61", stt: "#3130c0",
    llm: "#b45309", routing: "#006a61", memory: "#c7c4d8",
    goal: "#006a61", transfer: "#ba1a1a", storage: "#c7c4d8",
  };

  function evtLabel(type) { return EVT_LABEL[type] || type; }
  function evtDot(type) {
    for (const [prefix, group] of Object.entries(EVT_GROUP)) {
      if (type.startsWith(prefix)) return EVT_DOT[group] || "#c7c4d8";
    }
    return "#c7c4d8";
  }

  function outcomeChip(outcome, status) {
    const o = (outcome || status || "").toLowerCase();
    let cls = "bg-surface-container text-on-surface-variant";
    let label = outcome || status || "—";
    if (o === "handled" || o === "completed") { cls = "bg-secondary-container/50 text-secondary"; label = "Completed"; }
    else if (o.includes("transfer")) { cls = "bg-[#b45309]/10 text-[#b45309]"; label = "Human transfer"; }
    else if (o === "failed" || o === "error") { cls = "bg-error/10 text-error"; label = "Failed"; }
    else if (o === "callback_not_taken") { cls = "bg-[#0891b2]/10 text-[#0e7490]"; label = "Callback not saved"; }
    // Wanted the service and left with nothing saved: a lead the team should follow up.
    else if (o === "partial_interest_not_captured") { cls = "bg-[#0891b2]/10 text-[#0e7490]"; label = "Interested - not saved"; }
    else if (o === "abandoned") { cls = "bg-[#7c3aed]/10 text-[#6d28d9]"; label = "Caller hung up"; }
    return '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ' + cls + '">' + esc(label) + "</span>";
  }
  function statusDot(status) {
    const s = (status || "").toLowerCase();
    const color = s === "completed" ? "#006a61" : (s === "failed" ? "#ba1a1a" : (s === "in_progress" ? "#4f46e5" : "#c7c4d8"));
    return '<span style="width:8px;height:8px;border-radius:9999px;background:' + color + ';display:inline-block;margin-right:6px"></span>';
  }

  // ---- Calls list -----------------------------------------------------------
  views.calls = async function (params) {
    if (params && params[0]) return callDetail(params[0]);
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Calls</h1>' +
      '<p class="text-on-surface-variant mt-1 text-sm">Review call history, transcripts, and outcome details.</p></div></div>';
    app().innerHTML = layout("calls", header + '<div id="list" class="text-on-surface-variant">Loading...</div>');
    let calls = [];
    try { calls = await api("/v1/calls"); } catch (e) {}

    if (!calls || !calls.length) {
      document.getElementById("list").innerHTML =
        '<div class="' + C.card + ' text-center py-16">' +
        '<div class="text-primary-container mb-3">' + icon("call", 40) + "</div>" +
        '<div class="text-lg font-medium">No calls yet</div>' +
        '<p class="text-sm text-on-surface-variant mt-1">Your call history will appear here once agents start handling calls.</p></div>';
      return;
    }

    const th = (t, extra) => '<th class="px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-on-surface-variant ' + (extra || "text-left") + '">' + t + "</th>";
    const rows = calls.map((c) =>
      '<tr class="border-b border-outline-variant/20 hover:bg-surface-container/30 transition-colors last:border-0 cursor-pointer" onclick="location.hash=\'#/calls/' + esc(c.id) + '\'">' +
      '<td class="px-4 py-3"><div class="font-medium text-sm">' + esc(c.from_number || "Unknown") + "</div>" +
      '<div class="text-xs text-on-surface-variant">' + fmtDate(c.created_at) + "</div></td>" +
      '<td class="px-4 py-3">' + outcomeChip(c.outcome, c.status) + "</td>" +
      '<td class="px-4 py-3 text-sm">' + (c.language ? '<span class="text-xs px-2 py-0.5 rounded-full bg-surface-container">' + esc(c.language) + "</span>" : "—") + "</td>" +
      '<td class="px-4 py-3 text-sm">' + fmtDur(c.duration_ms) + "</td>" +
      '<td class="px-4 py-3 text-sm">' + (c.cost_estimate != null ? "INR " + c.cost_estimate : "—") + "</td>" +
      '<td class="px-4 py-3 text-right"><a href="#/calls/' + esc(c.id) + '" class="' + C.ghost + ' text-xs px-3 py-1.5">View</a></td></tr>'
    ).join("");

    document.getElementById("list").innerHTML =
      '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="px-5 py-4 border-b border-outline-variant/30 flex items-center justify-between">' +
      '<div class="font-medium">All calls</div>' +
      '<div class="text-sm text-on-surface-variant">' + calls.length + " shown</div></div>" +
      '<div class="overflow-x-auto"><table class="w-full"><thead class="bg-surface-container/30"><tr>' +
      [["Caller / Time"], ["Outcome"], ["Language"], ["Duration"], ["Cost"], ["", "text-right"]].map(([h, x]) => th(h, x)).join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>" +
      '<div class="px-4 py-3 border-t border-outline-variant/20 text-xs text-on-surface-variant">' + calls.length + " calls</div></div>";
  };

  // ---- Call detail ----------------------------------------------------------
  // What each runtime failure code means for whoever is on the hook for the call.
  const FAILURE_BLURB = {
    provider_quota: "A speech or language provider refused the request for billing reasons - most "
      + "likely the account is out of credits. Every call will fail until it is topped up.",
    speech_recognition_unavailable: "Speech recognition stopped mid-call, so the agent could not "
      + "hear the caller.",
    speech_synthesis_unavailable: "Speech synthesis stopped mid-call, so the agent could not speak. "
      + "The caller heard the greeting and then silence.",
    language_model_unavailable: "The language model stopped responding mid-call.",
    voice_not_supported: "The agent's voice is not one the speech service offers, so it could not "
      + "speak. Pick another voice in the agent's voice settings.",
    agent_not_running: "No voice agent picked up the call: the worker is not running or cannot "
      + "reach LiveKit.",
    voice_service_error: "The call ended with an error from the voice pipeline.",
  };

  async function callDetail(id) {
    app().innerHTML = layout("calls",
      '<a href="#/calls" class="inline-flex items-center gap-1 text-sm text-on-surface-variant hover:text-on-surface mb-4">' + icon("arrow_back", 16) + "All Calls</a>" +
      '<div id="d" class="text-on-surface-variant">Loading...</div>');
    let call, events = [], tr = null;
    try { call = await api("/v1/calls/" + id); } catch (e) { toast(e.message, "error"); return; }
    try { events = await api("/v1/calls/" + id + "/events"); } catch (e) {}
    try { tr = await api("/v1/calls/" + id + "/transcript"); } catch (e) {}
    let mems = [], goalResults = [], recording = null, turns = null, cost = null;
    try { turns = await api("/v1/calls/" + id + "/turns"); } catch (e) {}
    try { cost = await api("/v1/calls/" + id + "/cost"); } catch (e) {}
    try { mems = await api("/v1/calls/" + id + "/memories"); } catch (e) {}
    try { goalResults = await api("/v1/calls/" + id + "/goals"); } catch (e) {}
    try { recording = await api("/v1/calls/" + id + "/recording"); } catch (e) {}
    // Map goal_id -> name so the Goals card shows real names, not raw ids.
    const goalNames = {};
    if (call.agent_id) {
      try { (await api("/v1/goals?agent_id=" + call.agent_id) || []).forEach((g) => { goalNames[g.id] = g.name; }); }
      catch (e) {}
    }

    // ---- Header ---
    const header =
      '<div class="flex items-start justify-between gap-4 p-5 bg-surface-container-lowest rounded-xl border border-outline-variant/40 mb-6">' +
      '<div><div class="flex items-center gap-2 mb-1">' +
      '<span class="font-semibold text-lg">' + esc(call.from_number || "Unknown caller") + "</span>" +
      outcomeChip(call.outcome, call.status) + "</div>" +
      '<div class="text-sm text-on-surface-variant">' + fmtDate(call.created_at) + (call.language ? " · " + call.language : "") + (call.agent_id ? " · agent " + esc(call.agent_id.slice(0, 8)) : "") + "</div></div>" +
      '<div class="flex gap-2 shrink-0">' +
      (call.status !== "completed" ? '<a href="#/calls" onclick="event.preventDefault();fetch(\'/v1/calls/' + esc(id) + '/terminate\',{method:\'POST\',headers:{Authorization:\'Bearer \'+localStorage.getItem(\'vo_token\')}}).then(()=>location.reload())" class="' + C.ghost + ' text-xs">Terminate</a>' : "") +
      "</div></div>" +
      // A call that says only "failed" is no use to whoever has to act on it. The runtime records
      // why; show it here rather than making someone read the event timeline.
      (call.failure_code
        ? '<div class="p-4 rounded-xl border border-error/30 bg-error/[0.04] mb-6">' +
          '<div class="flex items-center gap-2 text-sm font-medium text-error">' + icon("error", 16) +
          "This call failed</div>" +
          '<p class="text-sm text-on-surface mt-1">' +
          esc(FAILURE_BLURB[call.failure_code] || "The call could not continue.") + "</p>" +
          (call.failure_reason
            ? '<p class="text-[11px] text-on-surface-variant mt-2 font-mono break-all">' +
              esc(call.failure_reason) + "</p>"
            : "") +
          '<p class="text-[11px] text-on-surface-variant mt-1">' + esc(call.failure_code) + "</p></div>"
        : "");

    // ---- KPI strip ---
    const kpis =
      '<div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">' +
      kpi("Status", statusDot(call.status) + esc(call.status)) +
      kpi("Duration", fmtDur(call.duration_ms)) +
      kpi("Cost", call.cost_estimate != null ? "INR " + call.cost_estimate : "—") +
      kpi("Disclosure", call.disclosure_played ? '<span class="text-secondary">Played</span>' : '<span class="text-on-surface-variant">Not played</span>') +
      "</div>";

    // ---- Cost breakdown: what the providers bill for this call, so the estimate can be checked ---
    let costHtml = "";
    if (cost && cost.components && Object.keys(cost.components).length) {
      const q = cost.quantities || {}, comp = cost.components, rates = cost.rates || {};
      const rows = [
        ["Telephony", comp.telephony_cost, (q.telephony_minutes || 0).toFixed(2) + " min", "INR " + rates.telephony_inr_per_minute + "/min"],
        ["Speech to text", comp.stt_cost, Math.round(q.stt_seconds || 0) + " s streamed", "INR " + rates.stt_inr_per_hour + "/hour"],
        ["Text to speech", comp.tts_cost, (q.tts_characters || 0) + " characters", "INR " + rates.tts_inr_per_10k_chars + "/10k chars"],
        ["Model input", comp.llm_input_cost, (q.llm_input_tokens || 0) + " tokens", "INR " + rates.llm_inr_per_million_input_tokens + "/1M"],
        ["Model output", comp.llm_output_cost, (q.llm_output_tokens || 0) + " tokens", "INR " + rates.llm_inr_per_million_output_tokens + "/1M"],
        ["Tools", comp.tool_cost, (q.tool_invocations || 0) + " calls", "INR " + rates.tool_inr_per_invocation + " each"],
        ["Platform (LiveKit, compute)", comp.infra_allocation, (q.infra_minutes || 0).toFixed(2) + " min", "INR " + rates.infra_inr_per_minute + "/min"],
      ];
      costHtml =
        '<div class="bg-surface-container-lowest rounded-xl border border-outline-variant/40 p-5 mb-6">' +
        '<div class="flex items-center justify-between mb-3"><h3 class="font-semibold">Cost breakdown</h3>' +
        '<div class="text-sm text-on-surface-variant">INR ' + (cost.total_inr != null ? cost.total_inr.toFixed(2) : "—") +
        (cost.per_minute_inr != null ? " · INR " + cost.per_minute_inr.toFixed(2) + "/min" : "") + "</div></div>" +
        '<table class="w-full text-sm"><tbody>' +
        rows.map((r) => '<tr class="border-t border-outline-variant/15"><td class="py-2">' + r[0] + '</td>' +
          '<td class="py-2 text-on-surface-variant">' + r[2] + '</td><td class="py-2 text-on-surface-variant">' + r[3] + '</td>' +
          '<td class="py-2 text-right font-medium">INR ' + (r[1] || 0).toFixed(2) + "</td></tr>").join("") +
        "</tbody></table>" +
        '<div class="text-xs text-on-surface-variant mt-3">Rates come from the tenant rate card (or APP_PRICING_* defaults). Set them from your provider invoices; the estimate is only as accurate as these rates.</div>' +
        "</div>";
    }

    // ---- Transcript ---
    let segHtml = '<div class="text-center py-8 text-on-surface-variant">' + icon("transcribe", 28) + '<div class="text-sm mt-2">No transcript yet</div></div>';
    if (tr && tr.segments_json) {
      try {
        const segs = JSON.parse(tr.segments_json);
        if (segs.length) {
          segHtml = segs.map((s) => {
            const isAgent = (s.speaker || "").toLowerCase().includes("agent");
            return '<div class="flex gap-3 mb-4 ' + (isAgent ? "flex-row-reverse" : "") + '">' +
              '<div class="shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-xs font-semibold ' +
              (isAgent ? "bg-primary-container/10 text-primary-container" : "bg-surface-container text-on-surface-variant") + '">' +
              (isAgent ? "A" : "C") + "</div>" +
              '<div class="max-w-[80%]"><div class="rounded-xl px-3 py-2 text-sm ' +
              (isAgent ? "bg-primary-container/8 border border-primary-container/20" : "bg-surface-container border border-outline-variant/30") + '">' +
              esc(s.text) + "</div>" +
              '<div class="text-xs text-on-surface-variant mt-1 ' + (isAgent ? "text-right" : "") + '">' +
              esc(s.speaker) + (s.language ? " · " + esc(s.language) : "") + "</div></div></div>";
          }).join("");
        }
      } catch (_) {}
    }

    // ---- Timeline --- (per-stage measurements are summarised in the turn card above)
    const evRows = (events || []).filter((e) => e.event_type !== "turn.metrics").map((e) => {
      const dot = evtDot(e.event_type);
      return '<div class="flex items-start gap-3 py-2.5 border-b border-outline-variant/15 last:border-0">' +
        '<div class="flex items-center gap-2 w-36 shrink-0">' +
        '<span style="width:8px;height:8px;border-radius:9999px;background:' + dot + ';shrink-0"></span>' +
        '<span class="text-xs text-on-surface-variant truncate">' + fmtDate(e.created_at).slice(11) + "</span></div>" +
        '<div class="flex-1 text-sm">' + esc(evtLabel(e.event_type)) + "</div>" +
        '<div class="text-xs text-on-surface-variant w-16 text-right shrink-0">' + (e.latency_ms != null ? e.latency_ms + " ms" : "") + "</div></div>";
    }).join("") || '<div class="text-center py-6 text-sm text-on-surface-variant">No events recorded.</div>';

    document.getElementById("d").innerHTML = header + kpis + turnCard(turns) +
      '<div class="grid lg:grid-cols-2 gap-6">' +
      '<div class="' + C.card + ' p-5"><div class="font-medium mb-4">Transcript</div>' +
      '<div class="space-y-1 max-h-[480px] overflow-y-auto">' + segHtml + "</div></div>" +
      '<div class="' + C.card + ' p-5"><div class="flex items-center justify-between mb-4">' +
      '<div class="font-medium">Timeline</div>' +
      '<div class="text-xs text-on-surface-variant">' + (events ? events.length : 0) + " events</div></div>" +
      '<div class="max-h-[480px] overflow-y-auto">' + evRows + "</div></div></div>" +
      callExtras(mems, goalResults, recording, goalNames);
  }

  function kpi(label, valueHtml) {
    return '<div class="' + C.card + ' p-4">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-1">' + esc(label) + "</div>" +
      '<div class="text-lg font-semibold">' + valueHtml + "</div></div>";
  }

  // Turn-by-turn response timing recorded by the voice worker, plus the settings the call ran with.
  function turnCard(t) {
    if (!t || !t.turns || !t.turns.length) return "";
    const ms = (v) => (v == null ? "—" : Number(v).toLocaleString("en-IN") + " ms");
    const ttfaCls = (v) => (v == null ? "text-on-surface-variant" : (v <= 1000 ? "text-secondary" : (v <= 2000 ? "text-[#b45309]" : "text-error")));
    const cfg = t.config || {};
    const chip = (k, v) => (v == null || v === "" ? "" :
      '<span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container text-xs"><span class="text-on-surface-variant">' + esc(k) + '</span><span class="font-medium text-on-surface">' + esc(v) + "</span></span>");
    const chips = [
      chip("Model", cfg.llm_model),
      chip("Speech to text", cfg.stt_model ? cfg.stt_model + (cfg.stt_high_vad_sensitivity ? " · fast end-of-speech" : "") : null),
      chip("Turn end", cfg.turn_detection ? cfg.turn_detection + " · " + cfg.vad_min_silence + " s silence" : null),
      chip("Voice", cfg.tts_model ? cfg.tts_model + (cfg.speaker ? " · " + cfg.speaker : "") + (cfg.tts_chunking ? " · " + cfg.tts_chunking + " chunks" : "") : null),
      chip("Knowledge prefetch", cfg.knowledge_prefetch == null ? null : (cfg.knowledge_prefetch ? "on" : "off")),
      chip("Config", cfg.config_key),
    ].join("");
    const s = t.summary || {};
    const rows = t.turns.map((u) => {
      const tools = (u.tools || []).map((x) => esc(x.name) + " " + (x.ms == null ? "" : x.ms + " ms") + (x.error ? " ✕" : "")).join(", ");
      return "<tr class=\"border-b border-outline-variant/15 last:border-0\">" +
        '<td class="px-3 py-2.5 text-sm tabular-nums text-on-surface-variant">' + esc(u.turn) + "</td>" +
        '<td class="px-3 py-2.5 text-sm max-w-[260px] truncate" title="' + esc(u.caller_said || "") + '">' + esc(u.caller_said || "—") + "</td>" +
        '<td class="px-3 py-2.5 text-sm tabular-nums text-right">' + ms(u.transcript_delay_ms) + "</td>" +
        '<td class="px-3 py-2.5 text-sm tabular-nums text-right">' + ms(u.ttft_ms) + "</td>" +
        '<td class="px-3 py-2.5 text-sm tabular-nums text-right">' + ms(u.tts_ttfb_ms) + "</td>" +
        '<td class="px-3 py-2.5 text-xs text-on-surface-variant">' + (tools || "—") + "</td>" +
        '<td class="px-3 py-2.5 text-sm tabular-nums text-right font-semibold ' + ttfaCls(u.ttfa_ms) + '">' + ms(u.ttfa_ms) + "</td></tr>";
    }).join("");
    const th = (h, right) => '<th class="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-on-surface-variant/70 border-b border-outline-variant/30 whitespace-nowrap ' + (right ? "text-right" : "text-left") + '">' + h + "</th>";
    return '<div class="' + C.card + ' p-5 mb-6">' +
      '<div class="flex flex-wrap items-start justify-between gap-3 mb-3"><div><div class="font-medium">Response timing, turn by turn</div>' +
      '<div class="text-xs text-on-surface-variant mt-0.5">How long the caller waited after each question. Target: first audio within 1 000 ms.</div></div>' +
      (s.ttfa && s.ttfa.p50 != null ? '<div class="text-xs text-on-surface-variant">median <span class="font-semibold ' + ttfaCls(s.ttfa.p50) + '">' + ms(s.ttfa.p50) + "</span> · slowest " + ms(s.ttfa.max) +
        (s.ttfa.under_target_pct != null ? " · " + s.ttfa.under_target_pct + "% under 1 s" : "") + "</div>" : "") + "</div>" +
      '<div class="overflow-x-auto"><table class="w-full"><thead><tr>' + th("#") + th("Caller asked") + th("Transcript wait", 1) + th("Model first token", 1) + th("Speech first byte", 1) + th("Tools") + th("First audio", 1) +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>" +
      (chips ? '<div class="flex flex-wrap gap-2 mt-4 pt-4 border-t border-outline-variant/15">' + chips + "</div>" : "") + "</div>";
  }

  function callExtras(mems, goals, recording, goalNames) {
    const memHtml = (mems && mems.length)
      ? mems.map((m) => '<div class="py-2 border-b border-outline-variant/15 last:border-0">' +
          '<span class="' + C.pill + '">' + esc(m.kind) + "</span> " +
          '<span class="text-sm">' + esc(m.content) + "</span></div>").join("")
      : '<div class="text-sm text-on-surface-variant py-2">No memories captured.</div>';
    const goalHtml = (goals && goals.length)
      ? goals.map((g) => '<div class="flex items-center gap-2 py-2 border-b border-outline-variant/15 last:border-0 text-sm">' +
          '<span class="' + (g.achieved ? "text-secondary" : "text-error") + '">' + (g.achieved ? "\u2713" : "\u2717") + "</span>" +
          "<span>" + esc((goalNames && goalNames[g.goal_id]) || (g.goal_id || "").slice(0, 8)) + "</span></div>").join("")
      : '<div class="text-sm text-on-surface-variant py-2">No goals evaluated.</div>';
    const recHtml = (recording && recording.url)
      ? '<audio controls src="' + esc(recording.url) + '" class="w-full mt-1"></audio>'
      : '<div class="text-sm text-on-surface-variant py-2">Recording not available yet.</div>';
    return '<div class="grid lg:grid-cols-3 gap-6 mt-6">' +
      '<div class="' + C.card + ' p-5"><div class="font-medium mb-3">Memories</div>' + memHtml + "</div>" +
      '<div class="' + C.card + ' p-5"><div class="font-medium mb-3">Goals</div>' + goalHtml + "</div>" +
      '<div class="' + C.card + ' p-5"><div class="font-medium mb-3">Recording</div>' + recHtml + "</div></div>";
  }
})();

/* ---- Knowledge bases ----------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, icon } = V;

  // ── Voice-optimized clinic templates (Chunk 4) ─────────────────────────────
  // Content is pre-written for voice: short declarative sentences, no bullet
  // lists (a voice agent reads aloud), no Markdown. Each entry has:
  //   label      – shown in the category select + document title default
  //   category   – stored on the Document (Chunk 3)
  //   placeholder – sample text shown in the textarea
  //   tip        – one-line writing guide shown in the modal
  const DOC_TEMPLATES = [
    {
      label: "Opening hours & schedule",
      category: "hours",
      placeholder: "We are open Monday to Saturday from 9 AM to 8 PM. We are closed on Sundays and national holidays. The last appointment is at 7:30 PM.",
      tip: "Speak in full sentences. Callers will hear this read aloud.",
    },
    {
      label: "Services & treatments",
      category: "services",
      placeholder: "We offer general dentistry, root canal treatment, dental implants, braces, and teeth whitening. All treatments are performed by certified dentists with at least 10 years of experience.",
      tip: "List your most common services. Avoid medical jargon.",
    },
    {
      label: "Pricing & fees",
      category: "pricing",
      placeholder: "Consultation costs INR 300. Dental cleaning starts at INR 800. Root canal treatment starts at INR 2500. Dental implants start at INR 15000. Prices may vary based on complexity.",
      tip: "Give ranges or starting prices. Say INR not Rs so the agent speaks clearly.",
    },
    {
      label: "Insurance & payments",
      category: "insurance",
      placeholder: "We accept Star Health, United India, and New India Assurance insurance. We also accept cash, UPI, and all major credit and debit cards. Insurance claims must be submitted on the day of treatment.",
      tip: "Name your insurance providers explicitly. Avoid abbreviations.",
    },
    {
      label: "Appointment policies",
      category: "policies",
      placeholder: "Please arrive 10 minutes before your scheduled appointment. If you need to cancel or reschedule, please call at least 24 hours in advance. Walk-ins are welcome subject to availability.",
      tip: "Keep it to 2-3 sentences. Callers ask this at the end of booking.",
    },
    {
      label: "Doctors & staff",
      category: "staff",
      placeholder: "Dr. Ananya Sharma is our lead dentist with 15 years of experience in cosmetic and restorative dentistry. Dr. Ravi Kumar specialises in orthodontics and implants.",
      tip: "Include name, specialisation, and a brief credential. One sentence per doctor.",
    },
    {
      label: "Location & directions",
      category: "location",
      placeholder: "We are located at 45 MG Road, Bengaluru, near Indiranagar Metro Station Exit 2. Free parking is available behind the building. Our landmark is the State Bank of India branch.",
      tip: "Include a landmark. Callers asking for directions need audible cues, not a map.",
    },
    {
      label: "After-hours & emergencies",
      category: "emergency",
      placeholder: "For dental emergencies outside clinic hours, please call our emergency line at plus 91 98000 00000. Severe toothaches, broken teeth, or swelling are considered emergencies.",
      tip: "Speak the phone number in full. Do not use symbols like + or brackets.",
    },
    {
      label: "FAQ",
      category: "faq",
      placeholder: "We do not require a referral to book an appointment. Children above 3 years are welcome. We offer evening appointments until 7:30 PM on weekdays.",
      tip: "One answer per sentence. Write what callers actually ask repeatedly.",
    },
    {
      label: "Custom",
      category: null,
      placeholder: "Write anything this agent should know\u2026",
      tip: "Write clearly and naturally. The agent will use this verbatim when answering callers.",
    },
  ];

  const STATUS_STYLE = {
    ready:    { dot: "#006a61", label: "Ready" },
    indexing: { dot: "#4f46e5", label: "Indexing\u2026" },
    pending:  { dot: "#b45309", label: "Pending" },
    error:    { dot: "#ba1a1a", label: "Error" },
  };

  // Category display config (Chunk 3)
  const CAT_META = {
    hours:     { icon: "schedule",        color: "#4f46e5", label: "Hours" },
    services:  { icon: "medical_services", color: "#006a61", label: "Services" },
    pricing:   { icon: "payments",         color: "#b45309", label: "Pricing" },
    insurance: { icon: "health_and_safety",color: "#3130c0", label: "Insurance" },
    policies:  { icon: "policy",           color: "#777587", label: "Policies" },
    staff:     { icon: "people",           color: "#006a61", label: "Staff" },
    location:  { icon: "location_on",      color: "#b45309", label: "Location" },
    emergency: { icon: "emergency",        color: "#ba1a1a", label: "Emergency" },
    faq:       { icon: "quiz",             color: "#4f46e5", label: "FAQ" },
  };

  function catPill(category) {
    if (!category) return "";
    const m = CAT_META[category] || { icon: "label", color: "#777587", label: category };
    return '<span class="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-medium uppercase tracking-wide" style="background:' + m.color + '18;color:' + m.color + '">' +
      '<span class="material-symbols-outlined text-[10px]">' + m.icon + "</span>" + esc(m.label) + "</span>";
  }

  // ── Main view ──────────────────────────────────────────────────────────────
  views.knowledge = async function () {
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Knowledge</h1>' +
      '<p class="text-on-surface-variant mt-1 text-sm">Manage the information your agents use to answer caller questions accurately.</p></div>' +
      (window.__vo.can.manageAgents() ? '<button id="new_kb" class="' + C.btn + '">' + icon("add", 18) + " New knowledge base</button>" : "") + "</div>";
    app().innerHTML = layout("knowledge", header + '<div id="kb-list">Loading\u2026</div>');
    bind("new_kb", "click", showCreateKB);
    await refresh();
  };

  // ── Chunk 2: fetch agent→KB map to show connected agents per KB ────────────
  async function buildAgentKbMap() {
    let agents = [];
    try { agents = await api("/v1/analytics/agents?range=30d"); agents = (agents || {}).agents || []; } catch (_) {}
    // For each agent, look up its config to get knowledge_base_id.
    const map = {}; // kb_id -> [agent name, ...]
    await Promise.all((agents || []).map(async (a) => {
      try {
        const cfg = await api("/v1/agents/" + a.agent_id + "/config");
        const kbId = (cfg || {}).knowledge_base_id;
        if (kbId) {
          map[kbId] = map[kbId] || [];
          map[kbId].push(a.name || a.agent_id);
        }
      } catch (_) {}
    }));
    return map;
  }

  async function refresh() {
    let kbs = [];
    try { kbs = await api("/v1/knowledge-bases"); } catch (e) {}

    if (!kbs || !kbs.length) {
      document.getElementById("kb-list").innerHTML =
        '<div class="' + C.card + ' text-center py-16">' +
        '<div class="text-primary-container mb-3">' + icon("menu_book", 44) + "</div>" +
        '<div class="text-lg font-medium">No knowledge bases yet</div>' +
        '<p class="text-sm text-on-surface-variant mt-1 mb-5 max-w-md mx-auto">' +
        "A knowledge base holds the information your agent uses to answer questions \u2014 opening hours, services, pricing, policies.</p>" +
        '<button id="ks_empty" class="' + C.btn + ' mx-auto">' + icon("add", 18) + " Create knowledge base</button></div>";
      bind("ks_empty", "click", showCreateKB);
      return;
    }

    // Fetch documents + agent-KB map in parallel (Chunk 2)
    const docsByKB = {};
    const [agentKbMap] = await Promise.all([
      buildAgentKbMap(),
      ...kbs.map(async (kb) => {
        try { docsByKB[kb.id] = await api("/v1/knowledge-bases/" + kb.id + "/documents"); }
        catch (_) { docsByKB[kb.id] = []; }
      }),
    ]);

    document.getElementById("kb-list").innerHTML =
      kbs.map((kb) => renderKB(kb, docsByKB[kb.id] || [], agentKbMap[kb.id] || [])).join("") +
      (window.__vo.can.manageAgents() ? '<button id="new_kb2" class="' + C.ghost + ' mt-4">' + icon("add", 16) + " New knowledge base</button>" : "");
    bind("new_kb2", "click", showCreateKB);

    // Bind per-KB and per-doc actions
    document.querySelectorAll(".kb-add-doc").forEach((b) => b.addEventListener("click", () => showAddDoc(b.dataset.kb)));
    document.querySelectorAll(".kb-test").forEach((b)   => b.addEventListener("click", () => showTest(b.dataset.kb, b.dataset.name)));
    document.querySelectorAll(".doc-delete").forEach((b) => b.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Remove this document? The agent will no longer have access to it.")) return;
      try {
        await api("/v1/knowledge-bases/" + b.dataset.kb + "/documents/" + b.dataset.doc, { method: "DELETE" });
        toast("Document removed"); await refresh();
      } catch (err) { toast(err.message, "error"); }
    }));
    // KB delete (Chunk 6 quality tests wired further down)
    document.querySelectorAll(".kb-delete").forEach((b) => b.addEventListener("click", async (e) => {
      e.stopPropagation();
      const name = b.dataset.name || "this knowledge base";
      if (!confirm("Delete \"" + name + "\"?\n\nThis will permanently delete the knowledge base and all its documents. Agents connected to it will stop using it. This cannot be undone.")) return;
      try {
        await api("/v1/knowledge-bases/" + b.dataset.kb, { method: "DELETE" });
        toast("Knowledge base deleted"); await refresh();
      } catch (err) { toast(err.message, "error"); }
    }));
    // Chunk 6: per-document retrieval quality test
    document.querySelectorAll(".doc-quality").forEach((b) => b.addEventListener("click", async () => {
      const kbId = b.dataset.kb;
      const query = b.dataset.title;
      const badge = b.closest(".doc-row").querySelector(".doc-quality-badge");
      b.disabled = true; b.textContent = "\u2026";
      try {
        const hits = await api("/v1/knowledge-bases/" + kbId + "/search", { method: "POST", body: { query, top_k: 1 } });
        const score = hits && hits.length ? Math.round(hits[0].score * 100) : 0;
        const color = score >= 70 ? "#006a61" : score >= 40 ? "#b45309" : "#ba1a1a";
        if (badge) badge.innerHTML = '<span style="color:' + color + '" class="text-[11px] font-semibold">' + score + "% match</span>";
        b.textContent = "Retest";
      } catch (_) { b.textContent = "Test"; }
      b.disabled = false;
    }));
  }

  // ── Chunk 5: redesigned KB card ────────────────────────────────────────────
  function renderKB(kb, docs, usedBy) {
    const totalChunks = docs.reduce((n, d) => n + (d.chunk_count || 0), 0);
    const hasError   = docs.some((d) => d.status === "error");
    const allReady   = docs.length > 0 && docs.every((d) => d.status === "ready");
    const anyIndex   = docs.some((d) => d.status === "indexing");
    const healthDot  = hasError ? "#ba1a1a" : allReady ? "#006a61" : anyIndex ? "#4f46e5" : "#b45309";
    const healthLbl  = hasError ? "Errors \u2014 check documents" : allReady ? "All ready" : anyIndex ? "Indexing\u2026" : docs.length ? "Pending" : "Empty";
    const healthCls  = hasError ? "text-error" : allReady ? "text-secondary" : "text-[#b45309]";

    // Chunk 2: connected-agents badge
    const agentsBadge = usedBy.length
      ? '<div class="flex items-center gap-1 text-[12px] text-on-surface-variant">' +
        '<span class="material-symbols-outlined text-[13px]">smart_toy</span>' +
        "Used by: " + usedBy.map(esc).join(", ") + "</div>"
      : '<div class="text-[12px] text-on-surface-variant/50">Not connected to any agent</div>';

    // Chunk 5: group documents by category
    const catGroups = {};
    docs.forEach((d) => {
      const cat = d.category || "_uncategorized";
      catGroups[cat] = catGroups[cat] || [];
      catGroups[cat].push(d);
    });
    const catOrder = ["hours","services","pricing","insurance","policies","staff","location","emergency","faq","_uncategorized"];
    const orderedCats = catOrder.filter((k) => catGroups[k]);

    function docRow(d) {
      const s = STATUS_STYLE[d.status] || STATUS_STYLE.pending;
      const statusText = s.label + (d.chunk_count ? " \u00b7 " + d.chunk_count + " chunk" + (d.chunk_count === 1 ? "" : "s") : "");
      return '<div class="doc-row flex items-center justify-between py-2 border-b border-outline-variant/10 last:border-0 group">' +
        '<div class="flex items-center gap-2.5 min-w-0 flex-1">' +
          '<span style="width:7px;height:7px;border-radius:9999px;background:' + s.dot + ';flex-shrink:0"></span>' +
          '<span class="text-[13px] font-medium text-on-surface truncate">' + esc(d.title) + "</span>" +
        "</div>" +
        '<div class="flex items-center gap-2 shrink-0 ml-2">' +
          '<span class="doc-quality-badge text-[11px] text-on-surface-variant/40"></span>' +
          // Chunk 6: test quality button
          (d.status === "ready"
            ? '<button class="doc-quality text-[11px] text-primary-container hover:underline" data-kb="' + esc(kb.id) + '" data-title="' + esc(d.title) + '">Test</button>'
            : "") +
          '<span class="text-[12px] text-on-surface-variant/60">' + esc(statusText) + (d.error ? " \u2014 " + esc(d.error) : "") + "</span>" +
          '<button class="doc-delete opacity-0 group-hover:opacity-100 text-on-surface-variant hover:text-error px-1 py-0.5 rounded transition-all" data-kb="' + esc(kb.id) + '" data-doc="' + esc(d.id) + '" title="Remove">' +
            icon("delete", 15) +
          "</button>" +
        "</div>" +
        "</div>";
    }

    const docSection = docs.length
      ? orderedCats.map((cat) => {
          const m = CAT_META[cat];
          const header = cat === "_uncategorized"
            ? ""
            : '<div class="flex items-center gap-1.5 pt-3 pb-1.5">' +
              '<span class="material-symbols-outlined text-[13px]" style="color:' + m.color + '">' + m.icon + "</span>" +
              '<span class="text-[11px] font-semibold uppercase tracking-widest" style="color:' + m.color + '">' + esc(m.label) + "</span>" +
              "</div>";
          return header + catGroups[cat].map(docRow).join("");
        }).join("")
      : '<div class="text-[13px] text-on-surface-variant py-4 text-center">No documents yet. Add one below.</div>';

    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl mb-5 shadow-sm overflow-hidden">' +
      // Header
      '<div class="px-5 py-4 border-b border-outline-variant/15">' +
        '<div class="flex items-start justify-between gap-4">' +
          '<div class="min-w-0 flex-1">' +
            '<div class="flex items-center gap-2 mb-1">' +
              '<span class="font-semibold text-[15px] text-on-surface">' + esc(kb.name) + "</span>" +
              '<span class="flex items-center gap-1 text-[12px] ' + healthCls + '">' +
                '<span style="width:6px;height:6px;border-radius:9999px;background:' + healthDot + '"></span>' +
                esc(healthLbl) +
              "</span>" +
            "</div>" +
            '<div class="flex items-center gap-3 flex-wrap">' +
              '<span class="text-[12px] text-on-surface-variant">' +
                docs.length + " doc" + (docs.length === 1 ? "" : "s") +
                (totalChunks ? " \u00b7 " + totalChunks + " chunks" : "") +
              "</span>" +
              agentsBadge +
            "</div>" +
          "</div>" +
          '<div class="flex items-center gap-2 shrink-0">' +
            '<button class="kb-test ' + C.ghost + ' text-[13px] py-1.5 px-3 flex items-center gap-1.5" data-kb="' + esc(kb.id) + '" data-name="' + esc(kb.name) + '">' +
              '<span class="material-symbols-outlined text-[15px]">search</span>Test retrieval' +
            "</button>" +
            '<button class="kb-add-doc ' + C.btn + ' text-[13px] py-1.5 px-3 flex items-center gap-1.5" data-kb="' + esc(kb.id) + '">' +
              icon("add", 15) + " Add content" +
            "</button>" +
            '<button class="kb-delete text-on-surface-variant/40 hover:text-error p-1.5 rounded-lg hover:bg-error/8 transition-all ml-1" data-kb="' + esc(kb.id) + '" data-name="' + esc(kb.name) + '" title="Delete knowledge base">' +
              '<span class="material-symbols-outlined text-[18px]">delete</span>' +
            "</button>" +
          "</div>" +
        "</div>" +
      "</div>" +
      // Documents
      '<div class="px-5 py-1">' + docSection + "</div>" +
      "</div>";
  }

  // ── Create KB ──────────────────────────────────────────────────────────────
  function showCreateKB() {
    const modal = openModal("New knowledge base",
      '<div class="space-y-3">' +
      '<div><label class="' + C.label + '">Name</label>' +
      '<input id="kb_name" class="' + C.input + '" placeholder="e.g. Clinic FAQ \u2014 Apollo Front Desk"/>' +
      '<p class="text-[12px] text-on-surface-variant mt-1">Give it a specific name so you can tell knowledge bases apart.</p></div>' +
      "</div>");
    modal.querySelector("#m_save").addEventListener("click", async () => {
      const name = document.getElementById("kb_name").value.trim();
      if (!name) return toast("Name required", "error");
      try { await api("/v1/knowledge-bases", { method: "POST", body: { name } }); modal.remove(); toast("Knowledge base created"); await refresh(); }
      catch (e) { toast(e.message, "error"); }
    });
  }

  // ── Add content (Chunks 3 + 4) ─────────────────────────────────────────────
  function showAddDoc(kbId) {
    const tplOpts = DOC_TEMPLATES.map((t, i) =>
      '<option value="' + i + '">' + esc(t.label) + "</option>"
    ).join("");

    const modal = openModal("Add content",
      '<div class="space-y-3">' +
      // Template picker
      '<div>' +
        '<label class="' + C.label + '">Content type</label>' +
        '<select id="doc_tpl" class="' + C.input + '">' + tplOpts + "</select>" +
      "</div>" +
      // Title
      '<div><label class="' + C.label + '">Title</label>' +
        '<input id="doc_title" class="' + C.input + '" placeholder="e.g. Opening hours"/>' +
      "</div>" +
      // Textarea + tip
      '<div>' +
        '<div class="flex items-baseline justify-between mb-1">' +
          '<label class="' + C.label + ' mb-0">Content</label>' +
          '<span id="doc_tip" class="text-[11px] text-on-surface-variant/60 italic"></span>' +
        "</div>" +
        '<textarea id="doc_text" rows="5" class="' + C.input + ' resize-none" placeholder=""></textarea>' +
        '<p class="text-[12px] text-on-surface-variant mt-1">Write in clear, spoken sentences. The agent reads this aloud to callers.</p>' +
      "</div>" +
      "</div>");

    const tplSel  = document.getElementById("doc_tpl");
    const titleEl = document.getElementById("doc_title");
    const textEl  = document.getElementById("doc_text");
    const tipEl   = document.getElementById("doc_tip");

    function applyTemplate(idx) {
      const t = DOC_TEMPLATES[idx];
      titleEl.value = t.label === "Custom" ? "" : t.label;
      textEl.placeholder = t.placeholder;
      if (tipEl) tipEl.textContent = t.tip || "";
    }
    applyTemplate(0);
    tplSel.addEventListener("change", () => applyTemplate(parseInt(tplSel.value)));

    modal.querySelector("#m_save").addEventListener("click", async () => {
      const title    = titleEl.value.trim();
      const text     = textEl.value.trim();
      const tplIdx   = parseInt(tplSel.value);
      const category = DOC_TEMPLATES[tplIdx] ? DOC_TEMPLATES[tplIdx].category : null;
      if (!title) return toast("Title required", "error");
      if (!text)  return toast("Content required", "error");
      const btn = modal.querySelector("#m_save");
      btn.textContent = "Saving\u2026"; btn.disabled = true;
      try {
        const body = { title, text };
        if (category) body.category = category;
        const d = await api("/v1/knowledge-bases/" + kbId + "/documents", { method: "POST", body });
        modal.remove();
        toast(d.status === "ready" ? "Document added and indexed" : "Document added (" + d.status + ")", d.status === "ready" ? "" : "error");
        await refresh();
      } catch (e) { toast(e.message, "error"); btn.textContent = "Save"; btn.disabled = false; }
    });
  }

  // ── Test retrieval ─────────────────────────────────────────────────────────
  function showTest(kbId, kbName) {
    const modal = openModal("Test retrieval: " + kbName,
      '<p class="text-[13px] text-on-surface-variant mb-4">Ask a question as a caller would. See which passage the agent retrieves to answer.</p>' +
      '<div class="flex gap-2 mb-4">' +
        '<input id="tq" class="' + C.input + ' flex-1" placeholder="e.g. what are your opening hours?"/>' +
        '<button id="tgo" class="' + C.btn + '"><span class="material-symbols-outlined text-[15px]">search</span></button>' +
      "</div>" +
      '<div id="tres" class="space-y-2.5"></div>');

    async function run() {
      const q = (document.getElementById("tq") || {}).value || "";
      if (!q.trim()) return;
      const res = document.getElementById("tres");
      if (res) res.innerHTML = '<div class="text-[13px] text-on-surface-variant">Searching\u2026</div>';
      try {
        const hits = await api("/v1/knowledge-bases/" + kbId + "/search", { method: "POST", body: { query: q.trim(), top_k: 5 } });
        if (!res) return;
        if (!hits || !hits.length) {
          res.innerHTML = '<div class="bg-surface-container rounded-xl p-4 text-[13px] text-on-surface-variant/70 text-center">' +
            "No relevant content found. Try adding more documents or rephrasing the question.</div>";
          return;
        }
        res.innerHTML =
          '<div class="text-[11px] font-semibold uppercase tracking-widest text-on-surface-variant/50 mb-2">Retrieved ' + hits.length + " passage" + (hits.length === 1 ? "" : "s") + "</div>" +
          hits.map((h) =>
            '<div class="rounded-xl border border-outline-variant/30 bg-surface-container/20 p-3.5">' +
              '<div class="text-[13px] text-on-surface leading-relaxed">' + esc(h.content) + "</div>" +
              '<div class="flex items-center gap-2 mt-2.5">' +
                '<div class="h-1 flex-1 rounded-full bg-surface-container overflow-hidden">' +
                  '<div style="width:' + Math.round(h.score * 100) + "%;height:100%;border-radius:9999px;background:" +
                  (h.score > 0.7 ? "#006a61" : h.score > 0.4 ? "#b45309" : "#c7c4d8") + '"></div>' +
                "</div>" +
                '<span class="text-[11px] text-on-surface-variant/60 shrink-0 tabular-nums">' + Math.round(h.score * 100) + "% match</span>" +
              "</div>" +
            "</div>"
          ).join("") +
          '<div class="text-[12px] text-on-surface-variant/60 mt-3 p-3 rounded-xl bg-surface-container">The agent uses the highest-scoring passage above to answer. If results are poor, add more specific documents or rephrase your content.</div>';
      } catch (e) { if (res) res.innerHTML = '<div class="text-[13px] text-error">' + esc(e.message) + "</div>"; }
    }
    document.getElementById("tgo").addEventListener("click", run);
    document.getElementById("tq").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
  }

  function openModal(title, bodyHtml) {
    const el = document.createElement("div");
    el.className = "fixed inset-0 z-40 flex items-start justify-center bg-black/30 p-6 overflow-auto";
    el.innerHTML =
      '<div class="bg-surface-container-lowest rounded-2xl shadow-xl w-full max-w-lg mt-12 p-6">' +
      '<div class="flex items-center justify-between mb-4"><h2 class="text-base font-semibold text-on-surface">' + esc(title) + "</h2>" +
      '<button id="m_close" class="text-on-surface-variant/50 hover:text-on-surface">' + icon("close", 20) + "</button></div>" +
      bodyHtml +
      '<div class="mt-5 flex gap-2"><button id="m_save" class="' + C.btn + '">Save</button>' +
      '<button id="m_cancel" class="' + C.ghost + '">Cancel</button></div></div>';
    document.body.appendChild(el);
    el.querySelector("#m_close").addEventListener("click", () => el.remove());
    el.querySelector("#m_cancel").addEventListener("click", () => el.remove());
    el.addEventListener("click", (e) => { if (e.target === el) el.remove(); });
    return el;
  }
})();

/* ---- Tools --------------------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, icon, fmtDate } = V;

  const KIND_META = {
    calendar: { icon: "calendar_month", color: "#4f46e5", label: "Calendar (Book)", desc: "Book appointments and manage scheduling", required: ["date", "slot", "patient_phone"] },
    calendar_reschedule: { icon: "edit_calendar", color: "#4f46e5", label: "Calendar (Reschedule)", desc: "Move an existing booking to a new date/slot", required: ["booking_id", "new_date", "new_slot"] },
    calendar_cancel: { icon: "event_busy", color: "#b45309", label: "Calendar (Cancel)", desc: "Cancel an existing booking", required: ["booking_id"] },
    calendar_availability: { icon: "event_available", color: "#006a61", label: "Calendar (Availability)", desc: "Check open appointment slots for a date", required: ["date"] },
    human_transfer: { icon: "support_agent", color: "#006a61", label: "Human Transfer", desc: "Transfer calls to a human agent when needed", required: [] },
    webhook: { icon: "webhook", color: "#3130c0", label: "Webhook", desc: "Call an external API with a custom payload", required: [] },
  };

  function kindPill(kind) {
    const m = KIND_META[kind] || { icon: "build", color: "#777587", label: kind };
    return '<span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-medium" style="background:' + m.color + '18;color:' + m.color + '">' +
      '<span class="material-symbols-outlined" style="font-size:12px">' + m.icon + '</span>' + esc(m.label) + '</span>';
  }
  function statusToggle(t) {
    const on = t.enabled;
    return '<button class="tool-toggle inline-flex items-center gap-2 px-2.5 py-1 rounded-full text-xs border transition cursor-pointer ' +
      (on ? 'border-secondary/40 text-secondary bg-secondary-container/20' : 'border-outline-variant/40 text-on-surface-variant') +
      '" data-id="' + esc(t.id) + '" data-enabled="' + (on ? '1' : '0') + '">' +
      '<span style="width:7px;height:7px;border-radius:9999px;background:' + (on ? '#006a61' : '#c7c4d8') + '"></span>' +
      (on ? 'Active' : 'Disabled') + '</button>';
  }
  function healthBadge(rate) {
    if (rate == null) return '<span class="text-xs text-on-surface-variant">No data</span>';
    const cls = rate >= 90 ? 'text-secondary' : (rate >= 70 ? 'text-[#b45309]' : 'text-error');
    return '<span class="text-xs font-medium ' + cls + '">' + rate + '% success</span>';
  }

  let _tools = [];

  views.tools = async function () {
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Tools</h1>' +
      '<p class="text-on-surface-variant mt-1 text-sm">Connect your agents to calendars, CRMs, and external services.</p></div>' +
      (window.__vo.can.manageAgents() ? '<button id="new" class="' + C.btn + '">' + icon("add", 18) + ' New Tool</button>' : "") + "</div>";
    app().innerHTML = layout("tools", header + '<div id="list" class="text-on-surface-variant">Loading...</div>');
    bind("new", "click", () => showCreate());
    await refresh();
  };

  async function refresh() {
    try { _tools = await api("/v1/tools"); } catch (e) { _tools = []; }

    // Fetch health for each tool in parallel.
    const healths = {};
    await Promise.all((_tools || []).map(async (t) => {
      try { healths[t.id] = await api("/v1/tools/" + t.id + "/health"); } catch (_) {}
    }));

    if (!_tools || !_tools.length) {
      document.getElementById("list").innerHTML =
        '<div class="mb-6"><div class="text-sm font-medium mb-3 text-on-surface-variant uppercase tracking-wide">Available integrations</div>' +
        '<div class="grid md:grid-cols-3 gap-4">' + Object.entries(KIND_META).map(([k, m]) =>
          '<div class="' + C.card + ' hover:border-primary-container/40 transition cursor-pointer tpl-add" data-kind="' + k + '">' +
          '<div class="flex items-center gap-3 mb-2"><span class="w-9 h-9 rounded-lg flex items-center justify-center" style="background:' + m.color + '18"><span class="material-symbols-outlined" style="color:' + m.color + ';font-size:20px">' + m.icon + '</span></span>' +
          '<div class="font-medium">' + esc(m.label) + '</div></div>' +
          '<p class="text-xs text-on-surface-variant">' + esc(m.desc) + '</p>' +
          '<button class="' + C.btn + ' w-full justify-center mt-3 text-xs">Add</button></div>'
        ).join("") + "</div>" +
        '<div class="' + C.card + ' text-center py-12 mt-4">' + icon("build", 36) +
        '<div class="font-medium mt-2">No tools configured yet</div>' +
        '<p class="text-sm text-on-surface-variant mt-1">Add a tool above to let your agents take actions during calls.</p></div>';
      document.querySelectorAll(".tpl-add").forEach((b) => b.addEventListener("click", () => showCreate(b.dataset.kind)));
      return;
    }

    const th = (t, extra) => '<th class="px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-on-surface-variant ' + (extra || "text-left") + '">' + t + "</th>";
    const rows = (_tools || []).map((t) => {
      const m = KIND_META[t.kind] || { icon: "build", color: "#777587" };
      const h = healths[t.id] || {};
      return '<tr class="border-b border-outline-variant/20 hover:bg-surface-container/30 transition-colors last:border-0">' +
        '<td class="px-4 py-3"><div class="flex items-center gap-3">' +
        '<span class="w-8 h-8 rounded-lg flex items-center justify-center shrink-0" style="background:' + m.color + '18">' +
        '<span class="material-symbols-outlined" style="color:' + m.color + ';font-size:18px">' + m.icon + '</span></span>' +
        '<div><div class="font-medium text-sm">' + esc(t.name.replace(/_/g, " ")) + '</div>' +
        (t.description ? '<div class="text-xs text-on-surface-variant">' + esc(t.description) + '</div>' : '') + '</div></div></td>' +
        '<td class="px-4 py-3">' + kindPill(t.kind) + '</td>' +
        '<td class="px-4 py-3">' + statusToggle(t) + '</td>' +
        '<td class="px-4 py-3">' + healthBadge(h.success_rate) +
        (h.total_executions ? '<div class="text-xs text-on-surface-variant">' + h.total_executions + ' runs · ' + (h.avg_latency_ms ? h.avg_latency_ms + 'ms avg' : '') + '</div>' : '') + '</td>' +
        '<td class="px-4 py-3 text-sm">' + (t.cost_inr > 0 ? 'INR ' + t.cost_inr + ' / call' : 'Free') + '</td>' +
        '<td class="px-4 py-3 text-right flex gap-1 justify-end">' +
        '<button class="' + C.ghost + ' text-xs px-2.5 py-1.5 tool_logs" data-id="' + esc(t.id) + '" data-name="' + esc(t.name) + '">Logs</button>' +
        '<button class="' + C.ghost + ' text-xs px-2.5 py-1.5 tool_edit" data-id="' + esc(t.id) + '">Edit</button>' +
        '<button class="' + C.ghost + ' text-xs px-2.5 py-1.5 tool_test" data-id="' + esc(t.id) + '">Test</button>' +
        '</td></tr>';
    }).join("");

    document.getElementById("list").innerHTML =
      '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="px-5 py-4 border-b border-outline-variant/30 flex items-center justify-between">' +
      '<div class="font-medium">Configured tools</div>' +
      '<div class="text-sm text-on-surface-variant">' + _tools.length + ' tool' + (_tools.length === 1 ? '' : 's') + '</div></div>' +
      '<div class="overflow-x-auto"><table class="w-full"><thead class="bg-surface-container/30"><tr>' +
      [["Tool"], ["Type"], ["Status"], ["Health"], ["Cost"], ["", "text-right"]].map(([h, x]) => th(h, x)).join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div></div>";

    document.querySelectorAll(".tool-toggle").forEach((b) => b.addEventListener("click", async () => {
      const nowOn = b.dataset.enabled === "1";
      try {
        await api("/v1/tools/" + b.dataset.id, { method: "PATCH", body: { enabled: !nowOn } });
        await refresh();
      } catch (e) { toast(e.message, "error"); }
    }));
    document.querySelectorAll(".tool_test").forEach((b) => b.addEventListener("click", async () => {
      b.textContent = "..."; b.disabled = true;
      try {
        const r = await api("/v1/tools/" + b.dataset.id + "/test", { method: "POST", body: { arguments: {} } });
        toast((r.status === "succeeded" ? "✓ " : "✕ ") + "Test " + r.status + (r.error ? ": " + r.error : ""), r.status === "succeeded" ? "" : "error");
      } catch (e) { toast(e.message, "error"); }
      finally { b.textContent = "Test"; b.disabled = false; }
    }));
    document.querySelectorAll(".tool_logs").forEach((b) => b.addEventListener("click", () => showLogs(b.dataset.id, b.dataset.name)));
    document.querySelectorAll(".tool_edit").forEach((b) => b.addEventListener("click", () => {
      const t = (_tools || []).find((x) => x.id === b.dataset.id);
      if (t) showEdit(t);
    }));
  }

  // ---- Webhook URL + config ------------------------------------------------
  function webhookConfigFields(kind, existing) {
    if (kind !== "webhook") return "";
    const cfg = existing ? (function () { try { return JSON.parse(existing || "{}") || {}; } catch (_) { return {}; } })() : {};
    const url = cfg.url || "", map = cfg.response_map || "", secret = cfg.secret || "";
    return '<div class="mt-4 pt-4 border-t border-outline-variant/30">' +
      '<div class="text-sm font-medium mb-3">Webhook Configuration</div>' +
      '<label class="' + C.label + '">Endpoint URL</label>' +
      '<input id="t_url" class="' + C.input + ' mb-3" placeholder="https://api.example.com/orders" value="' + esc(url) + '"/>' +
      '<label class="' + C.label + '">Signing secret</label>' +
      '<input id="t_secret" type="password" class="' + C.input + ' mb-1" placeholder="shared secret your endpoint verifies" value="' + esc(secret) + '"/>' +
      '<p class="text-xs text-on-surface-variant mb-3">Each request carries X-VoiceOps-Timestamp and X-VoiceOps-Signature (HMAC-SHA256 of "timestamp.body"). Verify it before trusting the call.</p>' +
      '<label class="' + C.label + '">Response field to read (optional)</label>' +
      '<input id="t_rmap" class="' + C.input + '" placeholder="e.g. order_id or data.id" value="' + esc(map) + '"/>' +
      '<p class="text-xs text-on-surface-variant mt-1">Your endpoint receives {tool, arguments, call_id, idempotency_key} as JSON and must answer 2xx with a JSON object. The value of this field is available to the agent as {value}.</p></div>';
  }

  // ---- Schema builder (required fields) ------------------------------------
  function schemaBuilder(existing) {
    const fields = (existing && existing.required) ? existing.required : [];
    const rows = fields.map((f, i) =>
      '<div class="flex items-center gap-2 mb-2 schema-row">' +
      '<input class="' + C.input + ' flex-1 schema-field" value="' + esc(f) + '" placeholder="field name"/>' +
      '<button class="schema-del ' + C.ghost + ' px-2 py-1.5 text-xs text-error hover:border-error/40 hover:text-error">Remove</button></div>'
    ).join("");
    return '<div class="mt-4 pt-4 border-t border-outline-variant/30">' +
      '<div class="text-sm font-medium mb-2">Required information to collect</div>' +
      '<p class="text-xs text-on-surface-variant mb-3">The agent will ask the caller for these fields before completing the goal.</p>' +
      '<div id="schema-rows">' + rows + '</div>' +
      '<button id="schema-add" class="' + C.ghost + ' text-xs mt-1">' + icon("add", 14) + ' Add field</button></div>';
  }
  function bindSchemaBuilder() {
    document.querySelectorAll(".schema-del").forEach((b) => b.addEventListener("click", () => b.closest(".schema-row").remove()));
    const addBtn = document.getElementById("schema-add");
    if (addBtn) addBtn.addEventListener("click", () => {
      const row = document.createElement("div");
      row.className = "flex items-center gap-2 mb-2 schema-row";
      row.innerHTML = '<input class="' + C.input + ' flex-1 schema-field" placeholder="field name"/>' +
        '<button class="schema-del ' + C.ghost + ' px-2 py-1.5 text-xs text-error hover:border-error/40 hover:text-error">Remove</button>';
      row.querySelector(".schema-del").addEventListener("click", () => row.remove());
      document.getElementById("schema-rows").appendChild(row);
    });
  }
  function readSchema() {
    const fields = [...document.querySelectorAll(".schema-field")].map((i) => i.value.trim()).filter(Boolean);
    return fields.length ? { required: fields } : null;
  }
  function readConfig(kind) {
    if (kind !== "webhook") return null;
    const url = (document.getElementById("t_url") || {}).value;
    const rmap = (document.getElementById("t_rmap") || {}).value;
    const secret = (document.getElementById("t_secret") || {}).value;
    const obj = {};
    if (url) obj.url = url.trim();
    if (secret && secret.trim()) obj.secret = secret.trim();
    if (rmap) obj.response_map = rmap.trim();
    return Object.keys(obj).length ? obj : null;
  }

  // ---- Create modal --------------------------------------------------------
  function showCreate(presetKind) {
    const kindOpts = Object.entries(KIND_META).map(([k, m]) =>
      '<option value="' + k + '"' + (k === presetKind ? " selected" : "") + ">" + m.label + "</option>").join("");
    const modal = openModal("New Tool",
      '<div class="space-y-4">' +
      '<div><label class="' + C.label + '">Tool name</label>' +
      '<input id="t_name" class="' + C.input + '" placeholder="e.g. book_appointment"/>' +
      '<p class="text-xs text-on-surface-variant mt-1">Use lowercase with underscores.</p></div>' +
      '<div class="grid grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Type</label><select id="t_kind" class="' + C.input + '">' + kindOpts + "</select></div>" +
      '<div><label class="' + C.label + '">Cost / call (INR)</label><input id="t_cost" class="' + C.input + '" type="number" min="0" step="0.1" value="0"/></div></div>' +
      '<div><label class="' + C.label + '">Description (optional)</label><input id="t_desc" class="' + C.input + '" placeholder="What does this tool do?"/></div>' +
      '<div id="t_wh">' + webhookConfigFields(presetKind, null) + '</div>' +
      '<div id="t_schema">' + schemaBuilder(presetKind && KIND_META[presetKind] ? { required: KIND_META[presetKind].required } : null) + '</div>' +
      '</div>');
    document.getElementById("t_kind").addEventListener("change", () => {
      const k = document.getElementById("t_kind").value;
      document.getElementById("t_wh").innerHTML = webhookConfigFields(k, null);
      // Prefill the required-fields builder with sensible defaults for the kind.
      const meta = KIND_META[k];
      document.getElementById("t_schema").innerHTML = schemaBuilder(meta ? { required: meta.required } : null);
      bindSchemaBuilder();
    });
    bindSchemaBuilder();
    modal.querySelector("#m_save").addEventListener("click", async () => {
      const name = document.getElementById("t_name").value.trim();
      if (!name) return toast("Tool name required", "error");
      const kind = document.getElementById("t_kind").value;
      try {
        await api("/v1/tools", { method: "POST", body: {
          name, kind,
          description: document.getElementById("t_desc").value.trim() || null,
          cost_inr: parseFloat(document.getElementById("t_cost").value) || 0,
          input_schema: readSchema(),
          config: readConfig(kind),
        } });
        modal.remove(); toast("Tool created"); await refresh();
      } catch (e) { toast(e.message, "error"); }
    });
  }

  // ---- Edit modal ----------------------------------------------------------
  function showEdit(t) {
    const modal = openModal("Edit " + t.name,
      '<div class="space-y-4">' +
      '<div><label class="' + C.label + '">Description</label><input id="t_desc" class="' + C.input + '" value="' + esc(t.description || "") + '"/></div>' +
      '<div class="grid grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Cost / call (INR)</label><input id="t_cost" class="' + C.input + '" type="number" value="' + t.cost_inr + '"/></div>' +
      '<div><label class="' + C.label + '">Timeout (ms)</label><input id="t_timeout" class="' + C.input + '" type="number" value="' + t.timeout_ms + '"/></div></div>' +
      '<div id="t_wh">' + webhookConfigFields(t.kind, t.config_json) + '</div>' +
      '<div id="t_schema">' + schemaBuilder(t.input_schema_json ? JSON.parse(t.input_schema_json) : null) + '</div>' +
      '</div>');
    bindSchemaBuilder();
    modal.querySelector("#m_save").addEventListener("click", async () => {
      try {
        await api("/v1/tools/" + t.id, { method: "PATCH", body: {
          description: document.getElementById("t_desc").value.trim() || null,
          cost_inr: parseFloat(document.getElementById("t_cost").value) || 0,
          timeout_ms: parseInt(document.getElementById("t_timeout").value) || 300,
          config: readConfig(t.kind),
        } });
        modal.remove(); toast("Saved"); await refresh();
      } catch (e) { toast(e.message, "error"); }
    });
  }

  // ---- Logs modal ----------------------------------------------------------
  async function showLogs(id, name) {
    const modal = openModal("Execution Logs: " + (name || id), '<div id="log-body" class="text-sm">Loading...</div>');
    try {
      const execs = await api("/v1/tools/" + id + "/executions");
      if (!execs.length) { document.getElementById("log-body").textContent = "No executions yet."; return; }
      const th = (t) => '<th class="pb-2 pr-4 text-xs font-medium uppercase tracking-wide text-on-surface-variant text-left">' + t + "</th>";
      const rows = execs.map((e) =>
        '<tr class="border-b border-outline-variant/15 last:border-0">' +
        '<td class="py-2 pr-4 text-xs text-on-surface-variant">' + fmtDate(e.created_at) + "</td>" +
        '<td class="py-2 pr-4"><span class="' + (e.status === "succeeded" ? "text-secondary" : "text-error") + ' text-xs font-medium">' + e.status + "</span></td>" +
        '<td class="py-2 pr-4 text-xs">' + (e.latency_ms ? e.latency_ms + " ms" : "--") + "</td>" +
        '<td class="py-2 text-xs text-on-surface-variant">' + esc(e.error || "") + "</td></tr>"
      ).join("");
      document.getElementById("log-body").innerHTML =
        '<table class="w-full"><thead><tr>' + ["Time", "Status", "Latency", "Error"].map(th).join("") + "</tr></thead><tbody>" + rows + "</tbody></table>";
    } catch (e) { document.getElementById("log-body").textContent = e.message; }
  }

  // ---- Modal primitive -----------------------------------------------------
  function openModal(title, bodyHtml) {
    const el = document.createElement("div");
    el.className = "fixed inset-0 z-40 flex items-start justify-center bg-black/30 p-6 overflow-auto";
    el.innerHTML =
      '<div class="bg-surface-container-lowest rounded-xl shadow-xl w-full max-w-lg mt-12 p-6">' +
      '<div class="flex items-center justify-between mb-4"><h2 class="text-lg font-semibold">' + esc(title) + '</h2>' +
      '<button id="m_close" class="text-on-surface-variant">' + icon("close", 20) + "</button></div>" +
      bodyHtml +
      '<div class="mt-5 flex gap-2"><button id="m_save" class="' + C.btn + '">Save</button>' +
      '<button id="m_cancel" class="' + C.ghost + '">Cancel</button></div></div>';
    document.body.appendChild(el);
    el.querySelector("#m_close").addEventListener("click", () => el.remove());
    el.querySelector("#m_cancel").addEventListener("click", () => el.remove());
    el.addEventListener("click", (e) => { if (e.target === el) el.remove(); });
    return el;
  }
})();

/* ---- Billing ------------------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, fmtDate, icon } = V;

  const NF0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  const NF2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  // Rupees: whole numbers for plan-sized amounts, paise where they matter (small provider costs).
  const inr = (v, dp) => "₹" + ((dp === 2 || (dp == null && Math.abs(Number(v || 0)) < 100 && Number(v || 0) % 1))
    ? NF2 : NF0).format(Number(v || 0));
  const mins = (v) => NF0.format(Math.round(Number(v || 0)));
  const costOn = (plan, minutes) =>
    Number(plan.monthly_inr) + Math.max(0, Number(minutes || 0) - Number(plan.included_minutes)) *
    Number(plan.overage_inr_per_minute);

  const STATUS_CHIP = {
    paid: ["#006a61", "Paid"], open: ["#b45309", "Open"], draft: ["#777587", "Draft"],
    void: ["#777587", "Void"], issued: ["#3130c0", "Issued"],
  };

  function periodLabel(sub) {
    if (!sub || !sub.current_period_start) return "";
    const start = fmtDate(sub.current_period_start).slice(0, 10);
    return sub.current_period_end
      ? start + " → " + fmtDate(sub.current_period_end).slice(0, 10)
      : "since " + start;
  }

  // What this period will be invoiced: the plan fee plus any minutes past the bundle.
  function thisPeriodCard(plan, sub, usage) {
    const used = Number(usage.unbilled_minutes || 0);
    const included = plan ? Number(plan.included_minutes) : 0;
    const rate = plan ? Number(plan.overage_inr_per_minute) : 0;
    const over = Math.max(0, used - included);
    const fee = plan ? Number(plan.monthly_inr) : 0;
    const overageInr = over * rate;
    const share = included ? Math.round((used / included) * 100) : 0;   // can exceed 100
    const pct = Math.min(100, share);                                    // the bar itself is capped
    const colour = over > 0 ? "#b45309" : (pct >= 85 ? "#b45309" : "#3525cd");

    const line = (label, value, strong) =>
      '<div class="flex items-center justify-between py-2 ' + (strong ? "" : "border-b border-outline-variant/15") + '">' +
      '<span class="text-sm ' + (strong ? "font-medium text-on-surface" : "text-on-surface-variant") + '">' + label + "</span>" +
      '<span class="text-sm tabular-nums ' + (strong ? "font-semibold" : "text-on-surface") + '">' + value + "</span></div>";

    return '<div class="' + C.card + ' lg:col-span-2">' +
      '<div class="flex flex-wrap items-start justify-between gap-4">' +
      '<div><div class="text-xs font-medium text-on-surface-variant uppercase tracking-wide">Estimated bill this period</div>' +
      '<div class="text-[2.25rem] leading-none font-bold tracking-tight mt-2 tabular-nums">' + inr(fee + overageInr, 0) + "</div>" +
      '<div class="text-sm text-on-surface-variant mt-2">' +
      (plan ? esc(plan.name) + " plan · " : "") +
      (over > 0 ? "includes " + mins(over) + " min over your bundle" : "no overage so far") + "</div></div>" +
      '<div class="text-right shrink-0"><div class="text-xs text-on-surface-variant">Minutes used</div>' +
      '<div class="text-xl font-semibold tabular-nums mt-1">' + mins(used) +
      '<span class="text-sm font-normal text-on-surface-variant"> of ' + mins(included) + "</span></div></div></div>" +

      '<div class="mt-5"><div class="h-2 rounded-full bg-surface-container overflow-hidden">' +
      '<div class="h-2 rounded-full" style="width:' + pct + "%;background:" + colour + '"></div></div>' +
      '<div class="flex items-center justify-between text-xs text-on-surface-variant mt-2">' +
      "<span>" + (over > 0
        ? mins(over) + " min over · charged at " + inr(rate, 0) + "/min"
        : mins(Math.max(0, included - used)) + " min left · " + inr(rate, 0) + "/min after that") + "</span>" +
      "<span>" + (included ? share + "% of your bundle" : "") + "</span></div></div>" +

      '<div class="mt-5 pt-1 border-t border-outline-variant/20">' +
      line("Plan fee", inr(fee, 0)) +
      line("Overage" + (over > 0 ? " · " + mins(over) + " min × " + inr(rate, 0) : ""), inr(overageInr, 0)) +
      line("Estimated total", inr(fee + overageInr, 0), true) + "</div>" +
      '<p class="text-xs text-on-surface-variant mt-3">Minutes are counted per call and rounded up. ' +
      "Your bundle resets when the period closes.</p></div>";
  }

  // The platform's own cost of serving those minutes — margin, not something the caller is charged.
  function costToServeCard(usage, billed) {
    const cost = Number(usage.unbilled_cost_inr || 0);
    const minutesUsed = Number(usage.unbilled_minutes || 0);
    const perMin = minutesUsed ? cost / minutesUsed : null;
    const margin = billed - cost;
    const marginPct = billed > 0 ? Math.floor((margin / billed) * 100) : null;
    const stat = (label, value, hint) =>
      '<div class="py-3 border-b border-outline-variant/15 last:border-0 last:pb-0">' +
      '<div class="text-xs text-on-surface-variant">' + label + "</div>" +
      '<div class="text-base font-semibold tabular-nums mt-0.5">' + value + "</div>" +
      (hint ? '<div class="text-xs text-on-surface-variant mt-0.5">' + hint + "</div>" : "") + "</div>";
    return '<div class="' + C.card + ' flex flex-col">' +
      '<div class="text-xs font-medium text-on-surface-variant uppercase tracking-wide">Cost to serve</div>' +
      '<div class="text-[2.25rem] leading-none font-bold tracking-tight mt-2 tabular-nums">' + inr(cost, 2) + "</div>" +
      '<div class="text-sm text-on-surface-variant mt-2">' +
      (perMin != null ? inr(perMin, 2) + " per minute of calls" : "no calls yet this period") + "</div>" +
      '<div class="mt-4">' +
      stat("Margin this period", inr(margin, 0) + (marginPct != null ? " · " + marginPct + "%" : ""),
           "The plan fee and overage, less what the providers charged.") +
      stat("Providers", "Speech, language model, telephony",
           '<a href="#/analytics" class="text-primary-container hover:underline">See where the time goes</a>') +
      "</div>" +
      '<div class="flex-1"></div>' +
      '<p class="text-xs text-on-surface-variant mt-4">This is what the calls cost to run. It is not charged to ' +
      "you — your invoice is the plan fee plus any overage.</p></div>";
  }

  function planCard(plan, sub, used, cheapestId, canChange) {
    const current = plan.id === sub.plan_id;
    const atUsage = costOn(plan, used);
    const perIncluded = Number(plan.monthly_inr) / Math.max(1, Number(plan.included_minutes));
    const badge = current
      ? '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-primary-container/10 text-primary-container">Current plan</span>'
      : (plan.id === cheapestId
        ? '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-secondary-container/20 text-secondary">Best at this usage</span>'
        : "");
    const row = (label, value) =>
      '<div class="flex items-baseline justify-between py-1.5 border-b border-outline-variant/15 last:border-0">' +
      '<span class="text-xs text-on-surface-variant">' + label + "</span>" +
      '<span class="text-xs font-medium tabular-nums">' + value + "</span></div>";

    return '<div class="rounded-2xl border p-6 flex flex-col ' +
      (current ? "border-primary-container/60 bg-primary-container/[0.04] shadow-sm" : "border-outline-variant/40 bg-surface-container-lowest") + '">' +
      '<div class="flex items-center justify-between gap-2 min-h-[24px]">' +
      '<div class="font-semibold">' + esc(plan.name) + "</div>" + badge + "</div>" +
      '<div class="mt-3 flex items-baseline gap-1"><span class="text-3xl font-bold tracking-tight tabular-nums">' +
      inr(plan.monthly_inr, 0) + '</span><span class="text-sm text-on-surface-variant">/month</span></div>' +
      '<div class="text-xs text-on-surface-variant mt-1">' + inr(perIncluded, 2) + " per included minute</div>" +
      '<div class="mt-4">' +
      row("Included minutes", mins(plan.included_minutes)) +
      row("After that", inr(plan.overage_inr_per_minute, 0) + "/min") +
      row("At " + mins(used) + " min this period", inr(atUsage, 0)) + "</div>" +
      '<div class="flex-1"></div>' +
      (current
        ? '<div class="mt-5 text-center text-xs text-on-surface-variant py-2.5">You are on this plan</div>'
        : (canChange
          ? '<button class="plan_pick ' + C.btn + ' w-full justify-center mt-5" data-id="' + esc(plan.id) +
            '" data-name="' + esc(plan.name) + '">Switch to ' + esc(plan.name) + "</button>"
          : '<div class="mt-5 text-center text-xs text-on-surface-variant py-2.5">Only the owner can change the plan</div>')) +
      "</div>";
  }

  function invoiceTable(invoices, canChange) {
    const rows = (invoices || []).map((i) => {
      const [colour, label] = STATUS_CHIP[i.status] || ["#777587", i.status];
      return "<tr>" +
        '<td class="' + C.td + '">' + fmtDate(i.period_start).slice(0, 10) + " → " + fmtDate(i.period_end).slice(0, 10) + "</td>" +
        '<td class="' + C.td + ' capitalize">' + esc(i.plan_id) + "</td>" +
        '<td class="' + C.td + ' text-right tabular-nums">' + mins(i.used_minutes) +
        (Number(i.overage_minutes) > 0 ? ' <span class="text-on-surface-variant">(' + mins(i.overage_minutes) + " over)</span>" : "") + "</td>" +
        '<td class="' + C.td + ' text-right tabular-nums">' + inr(i.subscription_inr, 0) + "</td>" +
        '<td class="' + C.td + ' text-right tabular-nums">' + inr(i.overage_inr, 0) + "</td>" +
        '<td class="' + C.td + ' text-right tabular-nums font-medium">' + inr(i.total_inr, 0) + "</td>" +
        '<td class="' + C.td + '"><span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium" ' +
        'style="background:' + colour + '1a;color:' + colour + '">' + esc(label) + "</span></td></tr>";
    }).join("");

    const head = ["Period", "Plan", "Minutes", "Plan fee", "Overage", "Total", "Status"].map((h, i) =>
      '<th class="' + C.th + (i >= 3 && i <= 5 ? " text-right" : "") + '">' + h + "</th>").join("");

    return '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="flex items-center justify-between gap-4 px-6 py-5 border-b border-outline-variant/25">' +
      '<div><div class="font-semibold">Invoices</div>' +
      '<div class="text-xs text-on-surface-variant mt-0.5">One per billing period, with the minutes it covered.</div></div>' +
      (canChange ? '<button id="gen" class="' + C.ghost + ' text-sm shrink-0">' + icon("receipt_long", 17) +
        "Close this period</button>" : "") + "</div>" +
      (rows
        ? '<div class="overflow-x-auto"><table class="w-full"><thead><tr>' + head + "</tr></thead><tbody>" + rows +
          "</tbody></table></div>"
        : '<div class="text-center py-10 px-6"><div class="text-on-surface-variant">' + icon("receipt_long", 30) + "</div>" +
          '<div class="font-medium mt-2">No invoices yet</div>' +
          '<p class="text-sm text-on-surface-variant mt-1 max-w-md mx-auto">When a billing period closes, the minutes ' +
          "used in it are rolled into an invoice and appear here. Nothing is charged before then.</p></div>") +
      "</div>";
  }

  views.billing = async function () {
    app().innerHTML = layout("billing", '<div id="b" class="text-sm text-on-surface-variant">Loading…</div>');
    let plans = [], sub = {}, usage = {}, invoices = [];
    try { plans = await api("/v1/billing/plans"); } catch (e) {}
    try { sub = await api("/v1/billing/subscription"); } catch (e) {}
    try { usage = await api("/v1/billing/usage"); } catch (e) {}
    try { invoices = await api("/v1/billing/invoices"); } catch (e) {}

    const canChange = V.can.changeBilling();
    const plan = (plans || []).find((p) => p.id === sub.plan_id) || (plans || [])[0];
    const used = Number(usage.unbilled_minutes || 0);
    const cheapest = (plans || []).slice().sort((a, b) => costOn(a, used) - costOn(b, used))[0];

    // A header that says which plan and period the numbers below belong to.
    const status = (sub.status || "active").toLowerCase();
    const header =
      '<div class="flex flex-wrap items-start justify-between gap-4 mb-6">' +
      '<div><h1 class="' + C.h1 + '">Billing</h1>' +
      '<p class="text-sm text-on-surface-variant mt-1">Your plan, what this period has used, and your invoices.</p></div>' +
      '<div class="flex items-center gap-2 shrink-0">' +
      '<span class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium ' +
      (status === "active" ? "bg-secondary-container/20 text-secondary" : "bg-surface-container text-on-surface-variant") + '">' +
      '<span style="width:6px;height:6px;border-radius:9999px;background:currentColor"></span>' +
      esc(plan ? plan.name : "No plan") + " · " + esc(status) + "</span>" +
      (periodLabel(sub) ? '<span class="' + C.pill + '">' + esc(periodLabel(sub)) + "</span>" : "") + "</div></div>";

    document.getElementById("b").innerHTML = header +
      '<div class="grid grid-cols-1 lg:grid-cols-3 gap-5 mb-8">' +
      (plan ? thisPeriodCard(plan, sub, usage) : "") +
      costToServeCard(usage, plan ? costOn(plan, used) : 0) + "</div>" +

      '<div class="mb-3"><div class="font-semibold text-base">Plans</div>' +
      '<p class="text-sm text-on-surface-variant mt-0.5">Every plan has the same features. What changes is how many ' +
      "minutes are included and what a minute costs after that.</p></div>" +
      '<div class="grid grid-cols-1 md:grid-cols-3 gap-5 mb-8">' +
      (plans || []).map((p) => planCard(p, sub, used, cheapest && cheapest.id, canChange)).join("") + "</div>" +
      (cheapest ? '<p class="text-xs text-on-surface-variant -mt-4 mb-8">At ' + mins(used) + " minutes this period, " +
        esc(cheapest.name) + " is the cheapest plan" + (cheapest.id === sub.plan_id ? " — the one you are on." :
        ", at " + inr(costOn(cheapest, used), 0) + " against " + inr(costOn(plan, used), 0) + " on " + esc(plan.name) +
        ". Switching applies from now on.") + "</p>" : "") +

      invoiceTable(invoices, canChange);

    document.querySelectorAll(".plan_pick").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Switch to " + b.dataset.name + "? The new bundle and rate apply from now; " +
                   "minutes already used this period stay on your current plan's terms.")) return;
      b.disabled = true;
      try { await api("/v1/billing/subscription", { method: "POST", body: { plan_id: b.dataset.id } });
        toast("You are on the " + b.dataset.name + " plan"); views.billing(); }
      catch (e) { toast(e.message, "error"); b.disabled = false; }
    }));
    bind("gen", "click", async () => {
      if (!confirm("Close this period and raise an invoice for the " + mins(used) + " minutes used so far?")) return;
      try { const inv = await api("/v1/billing/invoices/generate", { method: "POST", body: {} });
        toast("Invoice raised for " + inr(inv.total_inr, 0)); views.billing(); }
      catch (e) { toast(e.message, "error"); }
    });
  };
})();

/* ---- Settings (workspace, team & roles, security, activity, data) --------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, icon, state, can, ROLE_LABEL, setAuth, clearAuth } = V;

  // Role descriptions mirror docs/07-security/access-control.md; the server enforces them.
  const ROLES = [
    { key: "owner", label: "Owner", color: "#3525cd", blurb: "Full control of the workspace, including billing, member roles and ownership." },
    { key: "admin", label: "Admin", color: "#3130c0", blurb: "Runs the workspace: agents, knowledge, tools, members and data. Cannot change billing or grant owner." },
    { key: "agent_manager", label: "Agent manager", color: "#006a61", blurb: "Builds, configures and deploys agents; manages knowledge and tools; reviews calls." },
    { key: "analyst", label: "Analyst", color: "#b45309", blurb: "Reviews calls, transcripts, analytics and the activity log. Cannot change anything." },
    { key: "viewer", label: "Viewer", color: "#777587", blurb: "Read-only dashboards and call history." },
  ];
  const ROLE_BY_KEY = Object.fromEntries(ROLES.map((r) => [r.key, r]));
  const MATRIX = [
    ["View dashboards and call history", [1, 1, 1, 1, 1]],
    ["Read transcripts and call timelines", [1, 1, 1, 1, 1]],
    ["Create, configure and deploy agents", [1, 1, 1, 0, 0]],
    ["Manage knowledge, tools and phone numbers", [1, 1, 1, 0, 0]],
    ["Download call recordings", [1, 1, 1, 0, 0]],
    ["View the activity log", [1, 1, 1, 1, 0]],
    ["Invite and remove members", [1, 1, 0, 0, 0]],
    ["Change member roles and grant owner", [1, 0, 0, 0, 0]],
    ["View billing and invoices", [1, 1, 0, 0, 0]],
    ["Change plan and generate invoices", [1, 0, 0, 0, 0]],
    ["Run retention and erase customer data", [1, 1, 0, 0, 0]],
  ];
  const ACTIVITY_FILTERS = [
    ["", "All"], ["user.", "Sign-ins"], ["member.", "Members"], ["agent.", "Agents"],
    ["knowledge_base.", "Knowledge"], ["document.", "Documents"], ["tool.", "Tools"],
    ["recording.", "Recordings"], ["demo.", "Demos"], ["retention.", "Data"],
  ];
  const ACTION_TEXT = {
    "user.signup": "Created the workspace", "user.login": "Signed in", "user.switch_workspace": "Switched into this workspace",
    "user.password_change": "Changed their password", "member.invite": "Invited a member", "member.remove": "Removed a member",
    "member.role_update": "Changed a member's role", "agent.create": "Created an agent", "agent.update": "Updated an agent",
    "agent.deploy": "Deployed an agent", "agent.config.update": "Changed an agent's configuration",
    "knowledge_base.create": "Created a knowledge base", "knowledge_base.delete": "Deleted a knowledge base",
    "document.upload": "Added knowledge content", "document.delete": "Deleted knowledge content",
    "tool.create": "Created a tool", "tool.update": "Updated a tool", "recording.access": "Downloaded a recording",
    "call.terminate": "Ended a call", "retention.run": "Ran the retention purge", "customer.data.delete": "Erased a customer's data",
    "demo.create": "Created a demo", "demo.call_token": "Started a demo call", "demo.claim": "Kept a demo as a workspace",
    "demo.delete": "Deleted a demo", "goal.create": "Created a goal", "goal.delete": "Deleted a goal",
    "phone_number.create": "Provisioned a phone number", "phone_number.assign": "Assigned a phone number",
    "subscription.update": "Changed the plan", "invoice.generate": "Generated an invoice",
  };

  function rolePill(role, extraCls) {
    const r = ROLE_BY_KEY[role] || { label: role, color: "#777587" };
    return '<span class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ' + (extraCls || "") +
      '" style="background:' + r.color + '14;color:' + r.color + '">' +
      '<span style="width:6px;height:6px;border-radius:9999px;background:' + r.color + '"></span>' + esc(r.label) + "</span>";
  }
  function initials(email) { return esc((email || "?").trim()[0].toUpperCase()); }
  function avatar(email, size) {
    return '<div class="w-' + (size || 9) + ' h-' + (size || 9) + ' rounded-full bg-primary-container/10 text-primary-container text-xs font-semibold flex items-center justify-center shrink-0">' + initials(email) + "</div>";
  }
  function fmtWhen(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return String(iso).slice(0, 16);
    return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) + ", " +
      d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  }
  function cardHead(title, subtitle, right) {
    return '<div class="flex items-start justify-between gap-4 mb-5"><div class="min-w-0">' +
      '<div class="font-semibold text-on-surface">' + esc(title) + "</div>" +
      (subtitle ? '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(subtitle) + "</div>" : "") + "</div>" + (right || "") + "</div>";
  }
  function notice(ic, title, body) {
    return '<div class="' + C.card + ' text-center py-10">' +
      '<div class="w-12 h-12 rounded-full bg-surface-container flex items-center justify-center mx-auto mb-3 text-on-surface-variant">' + icon(ic, 24) + "</div>" +
      '<div class="text-sm font-medium text-on-surface">' + esc(title) + "</div>" +
      '<p class="text-xs text-on-surface-variant mt-1 max-w-sm mx-auto">' + esc(body) + "</p></div>";
  }
  function openModal(title, bodyHtml) {
    const wrap = document.createElement("div");
    wrap.id = "vo-modal";
    wrap.className = "fixed inset-0 z-50 flex items-center justify-center bg-on-surface/40 p-4";
    wrap.innerHTML = '<div class="bg-surface-container-lowest rounded-2xl shadow-xl w-full max-w-lg max-h-[90vh] overflow-y-auto">' +
      '<div class="flex items-center justify-between px-6 pt-5 pb-3"><div class="font-semibold text-on-surface">' + esc(title) + "</div>" +
      '<button id="vo-modal-x" class="text-on-surface-variant hover:text-on-surface">' + icon("close", 20) + "</button></div>" +
      '<div class="px-6 pb-6">' + bodyHtml + "</div></div>";
    document.body.appendChild(wrap);
    wrap.addEventListener("click", (e) => { if (e.target === wrap) wrap.remove(); });
    bind("vo-modal-x", "click", () => wrap.remove());
    return wrap;
  }
  const closeModal = () => { const m = document.getElementById("vo-modal"); if (m) m.remove(); };
  function tempPassword() {
    const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
    const buf = new Uint32Array(14);
    (window.crypto || window.msCrypto).getRandomValues(buf);
    return Array.from(buf, (n) => alphabet[n % alphabet.length]).join("");
  }
  async function copy(text) { try { await navigator.clipboard.writeText(text); toast("Copied"); } catch (e) { toast("Copy failed", "error"); } }

  // ---- page --------------------------------------------------------------------
  const TABS = [
    ["team", "Team & roles", "group", () => true],
    ["roles", "Permissions", "verified_user", () => true],
    ["security", "Security", "lock", () => true],
    ["activity", "Activity log", "history", () => can.viewAudit()],
    ["data", "Data & compliance", "database", () => can.compliance()],
  ];

  views.settings = async function (params) {
    const tab = (params && params[0]) || "team";
    const tabs = TABS.filter(([, , , show]) => show());
    const active = tabs.some(([k]) => k === tab) ? tab : tabs[0][0];
    const header =
      '<div class="flex items-start justify-between gap-4 mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Settings</h1>' +
      '<p class="text-sm text-on-surface-variant mt-0.5">Who can do what in this workspace, your account, and its data.</p></div></div>' +
      '<div class="flex flex-wrap gap-1.5 mb-6">' + tabs.map(([k, label, ic]) =>
        '<a href="#/settings/' + k + '" class="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-sm font-medium transition-colors ' +
        (k === active ? "bg-primary-container/10 text-primary-container" : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface") +
        '">' + icon(ic, 17) + esc(label) + "</a>").join("") + "</div>";
    app().innerHTML = layout("settings", header + '<div id="s" class="text-on-surface-variant">Loading…</div>');

    let me = null;
    try { me = await api("/v1/auth/me"); } catch (e) { document.getElementById("s").textContent = e.message; return; }
    if (me.role !== state.role || me.organization_name !== state.orgName) {
      setAuth(state.token, me.organization_id, me.email, me.role, me.organization_name);
    }
    const render = { team: renderTeam, roles: renderRoles, security: renderSecurity, activity: renderActivity, data: renderData }[active];
    await render(me);
  };

  // ---- workspace strip (top of every tab) ----------------------------------------
  function workspaceStrip(me) {
    const r = ROLE_BY_KEY[me.role] || { label: me.role, blurb: "" };
    const others = (me.memberships || []).filter((m) => !m.current);
    const switcher = others.length
      ? '<div class="flex items-center gap-2"><label class="text-xs text-on-surface-variant" for="ws_switch">Switch workspace</label>' +
        '<select id="ws_switch" class="' + C.input + ' w-auto py-1.5 text-sm">' +
        '<option value="">' + esc(me.organization_name) + "</option>" +
        others.map((m) => '<option value="' + esc(m.organization_id) + '">' + esc(m.organization_name) + " · " + esc(ROLE_LABEL[m.role] || m.role) + "</option>").join("") +
        "</select></div>"
      : "";
    return '<div class="' + C.card + ' mb-6"><div class="flex flex-wrap items-center justify-between gap-4">' +
      '<div class="flex items-center gap-4 min-w-0">' +
      '<div class="w-12 h-12 rounded-xl bg-primary-container/10 text-primary-container flex items-center justify-center shrink-0">' + icon("apartment", 26) + "</div>" +
      '<div class="min-w-0"><div class="text-lg font-semibold text-on-surface truncate">' + esc(me.organization_name) + "</div>" +
      '<div class="flex flex-wrap items-center gap-2 mt-1 text-sm text-on-surface-variant">' +
      "<span>You are " + rolePill(me.role) + "</span>" +
      '<span>· ' + me.member_count + (me.member_count === 1 ? " member" : " members") + "</span>" +
      '<span class="hidden sm:inline">· Workspace ID <code class="text-[11px] font-mono">' + esc(me.organization_id.slice(0, 8)) + "…</code></span></div>" +
      '<div class="text-xs text-on-surface-variant mt-1.5">' + esc(r.blurb) + "</div></div></div>" + switcher + "</div></div>";
  }
  function bindStrip(me) {
    bind("ws_switch", "change", async (e) => {
      const org = e.target.value;
      if (!org) return;
      try {
        const r = await api("/v1/auth/switch-workspace", { method: "POST", body: { organization_id: org } });
        setAuth(r.access_token, r.organization_id, state.email, r.role, r.organization_name);
        toast("Switched to " + r.organization_name);
        location.hash = "#/overview";
      } catch (err) { toast(err.message, "error"); e.target.value = ""; }
    });
  }

  // ---- Team & roles ----------------------------------------------------------------
  async function renderTeam(me) {
    if (!can.manageMembers()) {
      document.getElementById("s").innerHTML = workspaceStrip(me) +
        notice("group", "Member management is for owners and admins",
          "You can see your own role above. Ask an owner or admin to invite people or change roles.");
      bindStrip(me);
      return;
    }
    let members = [];
    try { members = await api("/v1/members"); } catch (e) { toast(e.message, "error"); }
    const owners = members.filter((m) => m.role === "owner").length;
    const rows = members.map((m) => {
      const r = ROLE_BY_KEY[m.role] || { blurb: "" };
      const lastOwner = m.role === "owner" && owners <= 1;
      const roleCell = (can.changeRoles() && m.manageable && !lastOwner)
        ? '<select class="mem-role text-sm rounded-lg border border-outline-variant/50 bg-surface-container-lowest px-2 py-1.5" data-id="' + esc(m.id) + '" data-prev="' + esc(m.role) + '" data-email="' + esc(m.email) + '">' +
          me.assignable_roles.map((k) => '<option value="' + k + '"' + (k === m.role ? " selected" : "") + ">" + esc(ROLE_LABEL[k] || k) + "</option>").join("") + "</select>"
        : rolePill(m.role) + (lastOwner ? '<span class="ml-2 text-[11px] text-on-surface-variant" title="A workspace always keeps at least one owner">last owner</span>' : "");
      const removable = m.manageable && !lastOwner;
      return '<tr class="hover:bg-surface-container/30 transition-colors">' +
        '<td class="px-3 py-3 align-middle"><div class="flex items-center gap-3 min-w-0">' + avatar(m.email) +
        '<div class="min-w-0"><div class="text-sm font-medium text-on-surface truncate">' + esc(m.email) +
        (m.is_you ? '<span class="ml-2 text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded bg-primary-container/10 text-primary-container">You</span>' : "") + "</div>" +
        '<div class="text-[11px] text-on-surface-variant truncate">' + esc(r.blurb) + "</div></div></div></td>" +
        '<td class="px-3 py-3 align-middle whitespace-nowrap">' + roleCell + "</td>" +
        '<td class="px-3 py-3 align-middle text-sm text-on-surface-variant whitespace-nowrap">' + esc(fmtWhen(m.created_at)) + "</td>" +
        '<td class="px-3 py-3 align-middle text-right">' + (removable
          ? '<button class="mem_rm text-xs font-medium text-on-surface-variant hover:text-error hover:underline" data-id="' + esc(m.id) + '" data-email="' + esc(m.email) + '" data-you="' + (m.is_you ? "1" : "0") + '">' + (m.is_you ? "Leave" : "Remove") + "</button>"
          : '<span class="text-[11px] text-on-surface-variant/60" title="' + (lastOwner ? "A workspace always keeps at least one owner" : "Only an owner can manage this member") + '">' + (lastOwner ? "protected" : "owner only") + "</span>") + "</td></tr>";
    }).join("");
    const th = (h, extra) => '<th class="text-left px-3 py-2.5 text-[11px] font-medium uppercase tracking-wide text-on-surface-variant/70 border-b border-outline-variant/30 ' + (extra || "") + '">' + h + "</th>";
    document.getElementById("s").innerHTML = workspaceStrip(me) +
      '<div class="' + C.card + '">' +
      cardHead("Members", members.length + (members.length === 1 ? " member" : " members") + " · " + owners + (owners === 1 ? " owner" : " owners"),
        '<button id="m_invite" class="' + C.btn + '">' + icon("person_add", 18) + "Invite member</button>") +
      '<div class="overflow-x-auto -mx-3"><table class="w-full"><thead><tr>' + th("Member") + th("Role") + th("Added") + th("", "text-right") +
      '</tr></thead><tbody class="divide-y divide-outline-variant/15">' + rows + "</tbody></table></div>" +
      '<div class="mt-4 pt-4 border-t border-outline-variant/15 flex flex-wrap gap-x-6 gap-y-1 text-[11px] text-on-surface-variant">' +
      "<span>" + icon("info", 13) + " Only owners change roles or manage other owners.</span>" +
      "<span>Admins invite up to admin.</span><span>The last owner can never be removed.</span></div></div>";
    bindStrip(me);
    bind("m_invite", "click", () => inviteModal(me));
    document.querySelectorAll(".mem_rm").forEach((b) => b.addEventListener("click", async () => {
      const you = b.dataset.you === "1";
      const q = you ? "Leave this workspace? You will lose access immediately." : "Remove " + b.dataset.email + " from this workspace?";
      if (!window.confirm(q)) return;
      try {
        await api("/v1/members/" + b.dataset.id, { method: "DELETE" });
        if (you) { clearAuth(); location.hash = "#/login"; return; }
        toast("Removed " + b.dataset.email);
        views.settings(["team"]);
      } catch (e) { toast(e.message, "error"); }
    }));
    document.querySelectorAll(".mem-role").forEach((sel) => sel.addEventListener("change", async () => {
      const prev = sel.dataset.prev;
      const next = sel.value;
      if (next === "owner" && !window.confirm("Make " + sel.dataset.email + " an owner? Owners have full control, including billing and your own role.")) { sel.value = prev; return; }
      try {
        await api("/v1/members/" + sel.dataset.id, { method: "PATCH", body: { role: next } });
        toast(sel.dataset.email + " is now " + (ROLE_LABEL[next] || next));
        views.settings(["team"]);
      } catch (e) { toast(e.message, "error"); sel.value = prev; }
    }));
  }

  function inviteModal(me) {
    const roles = me.assignable_roles.filter((k) => k !== "owner" || me.role === "owner");
    const body =
      '<div class="space-y-4">' +
      '<div><label class="' + C.label + '" for="i_email">Work email</label><input id="i_email" type="email" class="' + C.input + '" placeholder="teammate@clinic.com" /></div>' +
      '<div><div class="' + C.label + '">Role</div><div class="space-y-2">' + roles.map((k, i) => {
        const r = ROLE_BY_KEY[k];
        return '<label class="flex items-start gap-3 p-3 rounded-xl border border-outline-variant/40 hover:bg-surface-container/40 cursor-pointer">' +
          '<input type="radio" name="i_role" value="' + k + '"' + (k === "viewer" || (roles.length === 1 && i === 0) ? " checked" : "") + ' class="mt-1" />' +
          '<span class="min-w-0"><span class="flex items-center gap-2">' + rolePill(k) + "</span>" +
          '<span class="block text-xs text-on-surface-variant mt-1">' + esc(r.blurb) + "</span></span></label>";
      }).join("") + "</div></div>" +
      '<div><label class="' + C.label + '" for="i_pass">Temporary password</label>' +
      '<div class="flex gap-2"><input id="i_pass" class="' + C.input + ' font-mono" value="' + esc(tempPassword()) + '" />' +
      '<button type="button" id="i_gen" class="' + C.ghost + ' px-3" title="Generate another">' + icon("autorenew", 18) + "</button></div>" +
      '<p class="text-[11px] text-on-surface-variant mt-1">Share it with them privately. They can change it in Settings › Security after signing in.</p></div>' +
      '<div id="i_err" class="text-error text-sm min-h-[18px]"></div>' +
      '<div class="flex justify-end gap-2"><button id="i_cancel" class="' + C.ghost + '">Cancel</button>' +
      '<button id="i_save" class="' + C.btn + '">' + icon("person_add", 18) + "Send invite</button></div></div>";
    openModal("Invite a member", body);
    bind("i_gen", "click", () => { document.getElementById("i_pass").value = tempPassword(); });
    bind("i_cancel", "click", closeModal);
    bind("i_save", "click", async () => {
      const email = document.getElementById("i_email").value.trim();
      const password = document.getElementById("i_pass").value;
      const roleEl = document.querySelector('input[name="i_role"]:checked');
      const err = document.getElementById("i_err");
      err.textContent = "";
      if (!email || !email.includes("@")) { err.textContent = "Enter a valid email address."; return; }
      if (password.length < 8) { err.textContent = "The temporary password needs at least 8 characters."; return; }
      if (!roleEl) { err.textContent = "Choose a role."; return; }
      try {
        const m = await api("/v1/members", { method: "POST", body: { email, password, role: roleEl.value } });
        closeModal();
        openModal("Invite sent", '<div class="space-y-3">' +
          '<p class="text-sm text-on-surface-variant">' + esc(m.email) + " can now sign in as " + rolePill(m.role) + ". Share these details with them privately; the password is shown only once.</p>" +
          '<div class="rounded-xl bg-surface-container-low p-3 text-sm font-mono break-all"><div>Email: ' + esc(m.email) + "</div><div>Password: " + esc(password) + "</div></div>" +
          '<div class="flex justify-end gap-2"><button id="i_copy" class="' + C.ghost + '">' + icon("content_copy", 16) + "Copy</button>" +
          '<button id="i_done" class="' + C.btn + '">Done</button></div></div>');
        bind("i_copy", "click", () => copy("Email: " + m.email + "\nPassword: " + password + "\nSign in at " + location.origin + "/app/#/login"));
        bind("i_done", "click", () => { closeModal(); views.settings(["team"]); });
      } catch (e) { err.textContent = e.message; }
    });
  }

  // ---- Permissions matrix --------------------------------------------------------------
  async function renderRoles(me) {
    const head = "<tr><th class='text-left px-3 py-2.5 text-[11px] font-medium uppercase tracking-wide text-on-surface-variant/70 border-b border-outline-variant/30'>Capability</th>" +
      ROLES.map((r) => "<th class='px-3 py-2.5 text-[11px] font-medium uppercase tracking-wide border-b border-outline-variant/30 text-center " +
        (r.key === me.role ? "text-primary-container" : "text-on-surface-variant/70") + "'>" + esc(r.label) + (r.key === me.role ? "<div class='text-[9px] normal-case tracking-normal'>you</div>" : "") + "</th>").join("") + "</tr>";
    const rows = MATRIX.map(([cap, flags]) => "<tr>" +
      "<td class='px-3 py-2.5 text-sm text-on-surface'>" + esc(cap) + "</td>" +
      flags.map((f, i) => "<td class='px-3 py-2.5 text-center " + (ROLES[i].key === me.role ? "bg-primary-container/[0.04]" : "") + "'>" +
        (f ? '<span class="text-secondary">' + icon("check_circle", 18) + "</span>" : '<span class="text-outline-variant">' + icon("remove", 16) + "</span>") + "</td>").join("") + "</tr>").join("");
    document.getElementById("s").innerHTML = workspaceStrip(me) +
      '<div class="' + C.card + '">' + cardHead("What each role can do", "Enforced by the server on every request; the console only mirrors it.") +
      '<div class="overflow-x-auto -mx-3"><table class="w-full"><thead>' + head + "</thead><tbody class='divide-y divide-outline-variant/15'>" + rows + "</tbody></table></div>" +
      '<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-3 mt-6">' + ROLES.map((r) =>
        '<div class="rounded-xl border border-outline-variant/30 p-3.5' + (r.key === me.role ? " ring-2 ring-primary-container/30" : "") + '">' + rolePill(r.key) +
        '<p class="text-xs text-on-surface-variant mt-2 leading-relaxed">' + esc(r.blurb) + "</p></div>").join("") + "</div></div>";
    bindStrip(me);
  }

  // ---- Security ---------------------------------------------------------------------------
  async function renderSecurity(me) {
    const exp = me.token_expires_at ? new Date(me.token_expires_at) : null;
    const mins = exp ? Math.max(0, Math.round((exp - new Date()) / 60000)) : null;
    document.getElementById("s").innerHTML = workspaceStrip(me) +
      '<div class="grid lg:grid-cols-2 gap-6">' +
      '<div class="' + C.card + '">' + cardHead("Your account", "How you are signed in right now.") +
      '<div class="flex items-center gap-3 mb-4">' + avatar(me.email, 11) + '<div class="min-w-0"><div class="text-sm font-medium text-on-surface truncate">' + esc(me.email) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-0.5">' + rolePill(me.role) + " in " + esc(me.organization_name) + "</div></div></div>" +
      '<div class="divide-y divide-outline-variant/15 text-sm">' +
      '<div class="flex justify-between py-2.5"><span class="text-on-surface-variant">Session expires</span><span class="font-medium">' + (mins == null ? "—" : (mins + " min, at " + exp.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false }))) + "</span></div>" +
      '<div class="flex justify-between py-2.5"><span class="text-on-surface-variant">Workspaces you belong to</span><span class="font-medium">' + (me.memberships || []).length + "</span></div>" +
      '<div class="flex justify-between py-2.5"><span class="text-on-surface-variant">Sign-in method</span><span class="font-medium">Email and password</span></div></div>' +
      '<p class="text-[11px] text-on-surface-variant mt-4">Sessions last 60 minutes. Removing a member revokes their access on their next request, even with an unexpired session.</p>' +
      '<button id="sec_logout" class="' + C.ghost + ' mt-4">' + icon("logout", 16) + "Sign out</button></div>" +
      '<div class="' + C.card + '">' + cardHead("Change password", "Choose at least 8 characters. You stay signed in on this device.") +
      '<div class="space-y-3">' +
      '<div><label class="' + C.label + '" for="pw_cur">Current password</label><input id="pw_cur" type="password" autocomplete="current-password" class="' + C.input + '" /></div>' +
      '<div><label class="' + C.label + '" for="pw_new">New password</label><input id="pw_new" type="password" autocomplete="new-password" class="' + C.input + '" /></div>' +
      '<div><label class="' + C.label + '" for="pw_new2">Confirm new password</label><input id="pw_new2" type="password" autocomplete="new-password" class="' + C.input + '" /></div>' +
      '<div id="pw_err" class="text-error text-sm min-h-[18px]"></div>' +
      '<button id="pw_save" class="' + C.btn + '">' + icon("lock_reset", 18) + "Update password</button></div></div></div>";
    bindStrip(me);
    bind("sec_logout", "click", () => { clearAuth(); location.hash = "#/login"; });
    bind("pw_save", "click", async () => {
      const cur = document.getElementById("pw_cur").value, nw = document.getElementById("pw_new").value, nw2 = document.getElementById("pw_new2").value;
      const err = document.getElementById("pw_err");
      err.textContent = "";
      if (nw.length < 8) { err.textContent = "The new password needs at least 8 characters."; return; }
      if (nw !== nw2) { err.textContent = "The two new passwords do not match."; return; }
      try {
        await api("/v1/auth/change-password", { method: "POST", body: { current_password: cur, new_password: nw } });
        toast("Password updated");
        ["pw_cur", "pw_new", "pw_new2"].forEach((id) => { document.getElementById(id).value = ""; });
      } catch (e) { err.textContent = e.message; }
    });
  }

  // ---- Activity log ---------------------------------------------------------------------
  function describe(e) {
    let text = ACTION_TEXT[e.action] || e.action.replace(/[._]/g, " ");
    const md = e.metadata || {};
    if (e.action === "member.invite" && md.email) text = "Invited " + md.email + " as " + (ROLE_LABEL[md.role] || md.role);
    else if (e.action === "member.role_update" && md.email) text = "Changed " + md.email + " to " + (ROLE_LABEL[md.role] || md.role) + (md.previous_role ? " (was " + (ROLE_LABEL[md.previous_role] || md.previous_role) + ")" : "");
    else if (e.action === "member.remove" && md.email) text = "Removed " + md.email;
    else if (e.action === "user.login" && e.outcome !== "success") text = "Failed sign-in" + (md.email ? " for " + md.email : "");
    else if (e.action === "agent.update" && md.status) text = "Set an agent to " + md.status;
    if (e.outcome === "denied" && md.reason) text += " (denied: " + md.reason.replace(/_/g, " ") + ")";
    return text;
  }
  async function renderActivity(me, filter) {
    filter = filter || "";
    let entries = [];
    try { entries = await api("/v1/audit?limit=100" + (filter ? "&action=" + encodeURIComponent(filter) : "")); }
    catch (e) { document.getElementById("s").innerHTML = workspaceStrip(me) + notice("history", "Activity log unavailable", e.message); bindStrip(me); return; }
    const chips = ACTIVITY_FILTERS.map(([k, label]) =>
      '<button class="act-f px-3 py-1 rounded-full text-xs font-medium border transition-colors ' + (k === filter ? "border-primary-container/40 bg-primary-container/10 text-primary-container" : "border-outline-variant/40 text-on-surface-variant hover:text-on-surface") + '" data-f="' + esc(k) + '">' + esc(label) + "</button>").join("");
    const outcome = (o) => o === "success" ? '<span class="inline-flex items-center gap-1 text-xs font-medium text-secondary">' + icon("check_circle", 14) + "OK</span>"
      : o === "denied" ? '<span class="inline-flex items-center gap-1 text-xs font-medium text-error">' + icon("block", 14) + "Denied</span>"
      : '<span class="inline-flex items-center gap-1 text-xs font-medium text-[#b45309]">' + icon("error", 14) + "Failed</span>";
    const rows = entries.map((e) =>
      '<tr class="hover:bg-surface-container/30 transition-colors">' +
      '<td class="px-3 py-2.5 align-top text-xs text-on-surface-variant whitespace-nowrap" style="font-variant-numeric:tabular-nums">' + esc(fmtWhen(e.created_at)) + "</td>" +
      '<td class="px-3 py-2.5 align-top"><div class="text-sm text-on-surface">' + esc(describe(e)) + "</div>" +
      '<div class="text-[11px] text-on-surface-variant mt-0.5">' + esc(e.actor_email || (e.action.startsWith("demo.") ? "Guest" : "System")) + (e.source_ip ? " · " + esc(e.source_ip) : "") + "</div></td>" +
      '<td class="px-3 py-2.5 align-top whitespace-nowrap">' + outcome(e.outcome) + "</td></tr>").join("") ||
      '<tr><td colspan="3" class="px-3 py-8 text-center text-sm text-on-surface-variant">No activity recorded yet.</td></tr>';
    document.getElementById("s").innerHTML = workspaceStrip(me) +
      '<div class="' + C.card + '">' + cardHead("Activity log", "Every sign-in, role change, configuration change and sensitive download in this workspace. Append-only.") +
      '<div class="flex flex-wrap gap-1.5 mb-4">' + chips + "</div>" +
      '<div class="overflow-x-auto -mx-3"><table class="w-full"><tbody class="divide-y divide-outline-variant/15">' + rows + "</tbody></table></div></div>";
    bindStrip(me);
    document.querySelectorAll(".act-f").forEach((b) => b.addEventListener("click", () => renderActivity(me, b.dataset.f)));
  }

  // ---- Data & compliance -----------------------------------------------------------------
  async function renderData(me) {
    document.getElementById("s").innerHTML = workspaceStrip(me) +
      '<div class="grid lg:grid-cols-2 gap-6">' +
      '<div class="' + C.card + '">' + cardHead("Retention", "Recordings are kept 90 days and transcripts one year. Expired demos are removed too.") +
      '<p class="text-sm text-on-surface-variant mb-4">This runs automatically on a schedule. Run it now to purge anything past its window immediately.</p>' +
      '<button id="ret" class="' + C.ghost + '">' + icon("cleaning_services", 18) + "Run retention now</button></div>" +
      '<div class="' + C.card + ' border-error/20">' + cardHead("Erase a customer's data", "Right to erasure (DPDP / GDPR). Removes their stored memories permanently.") +
      '<label class="' + C.label + '" for="cust_id">Customer ID</label><input id="cust_id" class="' + C.input + ' font-mono" placeholder="customer UUID" />' +
      '<button id="cust_del" class="' + C.ghost + ' mt-3 text-error border-error/30 hover:bg-error/5">' + icon("delete_forever", 18) + "Delete customer data</button>" +
      '<p class="text-[11px] text-on-surface-variant mt-3">Every run is recorded in the activity log.</p></div></div>';
    bindStrip(me);
    bind("ret", "click", async () => {
      try { const r = await api("/v1/compliance/retention/run", { method: "POST" }); toast("Purged " + r.recordings_deleted + " recordings, " + r.transcripts_deleted + " transcripts, " + (r.demos_purged || 0) + " demos"); }
      catch (e) { toast(e.message, "error"); }
    });
    bind("cust_del", "click", async () => {
      const cid = document.getElementById("cust_id").value.trim();
      if (!cid) return toast("Enter a customer ID", "error");
      if (!window.confirm("Permanently delete all data for customer " + cid + "? This cannot be undone.")) return;
      try { const r = await api("/v1/compliance/customers/" + cid + "/data", { method: "DELETE" }); toast("Deleted " + r.memories_deleted + " memories"); document.getElementById("cust_id").value = ""; }
      catch (e) { toast(e.message, "error"); }
    });
  }
})();

/* ---- Instant demo (public: reachable without an account) ------------------ */
(function () {
  const V = window.__vo;
  const { esc, C, views, app, bind, icon, toast, setAuth } = V;

  const MAX_INFO = 20000;
  // Pinned browser SDK from the CDN origin the CSP already allows for scripts.
  const SDK_URL = "https://cdn.jsdelivr.net/npm/livekit-client@2.22.2/dist/livekit-client.umd.min.js";
  const CATS = [
    ["hours", "Opening hours & schedule", "We are open Monday to Saturday from 9 AM to 8 PM. Closed on Sundays and national holidays."],
    ["services", "Services & treatments", "We offer general dentistry, root canal treatment, dental implants, braces, and teeth whitening."],
    ["pricing", "Pricing & fees", "Consultation costs INR 300. Dental cleaning starts at INR 800. Root canal treatment starts at INR 2500."],
    ["insurance", "Insurance & payments", "We accept Star Health and New India Assurance. We also accept cash, UPI, and all major cards."],
    ["policies", "Appointment policies", "Please arrive 10 minutes early. Cancel or reschedule at least 24 hours in advance."],
    ["staff", "Doctors & staff", "Dr. Ananya Sharma is our lead dentist with 15 years of experience in cosmetic dentistry."],
    ["location", "Location & directions", "We are at 45 MG Road, Bengaluru, near Indiranagar Metro Station Exit 2. Free parking behind the building."],
    ["emergency", "After-hours & emergencies", "For dental emergencies outside clinic hours, call plus 91 98000 00000."],
    ["faq", "FAQ", "We do not require a referral. Children above 3 years are welcome. Evening appointments until 7:30 PM."],
  ];
  // Every speaker the Sarvam Bulbul v3 voice accepts (kept in sync with the API's ALLOWED_VOICES).
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const VOICES = [
    ["Female voices", ["ritu", "pooja", "simran", "kavya", "ishita", "shreya", "priya", "neha", "roopa",
      "suhani", "rupali", "tanya", "shruti", "kavitha"].map((v) => [v, cap(v) + (v === "ritu" ? " (default)" : "")])],
    ["Male voices", ["shubh", "rahul", "amit", "ratan", "rohan", "dev", "manan", "sumit", "aditya", "kabir", "varun", "aayan",
      "ashutosh", "advait"].map((v) => [v, cap(v)])],
  ];
  const LANGS = [["en-IN", "English (India)"], ["hi-IN", "Hindi"], ["te-IN", "Telugu"]];
  // Delivery. Named levels, matching the API's allowed values.
  const PACES = [["slow", "Slow"], ["normal", "Normal"], ["fast", "Fast"]];
  const EXPRESSIONS = [["flat", "Flat"], ["balanced", "Balanced"], ["lively", "Lively"]];
  const STATUS = {
    ready: ["#006a61", "Ready to call"], provisioning: ["#4f46e5", "Setting up"], failed: ["#ba1a1a", "Setup failed"],
    expired: ["#777587", "Expired"], claimed: ["#006a61", "Kept as a workspace"], deleted: ["#777587", "Deleted"],
  };
  const SAMPLE_QUESTIONS = ["What are your opening hours?", "How much does a consultation cost?", "Where are you located?", "Do you accept insurance?"];

  // ---- call state ------------------------------------------------------------
  let activeRoom = null;
  let timers = [];
  function clearTimers() { timers.forEach((t) => clearInterval(t)); timers = []; }
  async function hangUp() {
    const room = activeRoom;
    activeRoom = null;
    clearTimers();
    if (!room) return;
    // On a degraded connection disconnect() can sit unresolved, and anything awaiting it stalls
    // with it. Leaving the call is a local decision: give the server a moment to be told, then
    // carry on regardless.
    try {
      await Promise.race([room.disconnect(), new Promise((r) => setTimeout(r, 2000))]);
    } catch (e) { /* already closed */ }
  }
  window.addEventListener("hashchange", () => { if (activeRoom) hangUp(); });

  async function request(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : null,
    });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const err = new Error((data && data.detail) || ("Request failed (" + res.status + ")"));
      err.status = res.status;
      throw err;
    }
    return data;
  }
  const dot = (color) => '<span style="width:8px;height:8px;border-radius:9999px;background:' + color + ';display:inline-block;flex-shrink:0"></span>';

  // ---- public shell ------------------------------------------------------------
  function shell(inner) {
    return '<div class="min-h-screen bg-surface flex flex-col">' +
      '<header class="border-b border-outline-variant/20 bg-surface-container-lowest">' +
      '<div class="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">' +
      '<a href="#/demo" class="flex items-center gap-2.5">' +
      '<span class="material-symbols-outlined text-primary-container text-[22px]" style="font-variation-settings:\'FILL\' 1">graphic_eq</span>' +
      '<span class="font-bold text-base tracking-tight text-on-surface">VoiceOps</span>' +
      '<span class="ml-1 text-[11px] font-medium px-2 py-0.5 rounded-full bg-primary-container/10 text-primary-container">Live demo</span></a>' +
      '<a href="#/login" class="text-sm font-medium text-on-surface-variant hover:text-on-surface">Sign in</a></div></header>' +
      '<main class="flex-1 w-full max-w-5xl mx-auto px-6 py-10">' + inner + "</main>" +
      '<footer class="w-full max-w-5xl mx-auto px-6 pb-8 text-xs text-on-surface-variant/70">' +
      "Demo agents are deleted automatically after 24 hours. Calls end after 5 minutes and are not recorded.</footer></div>";
  }
  function notice(ic, title, body, actionHtml) {
    return '<div class="' + C.card + ' text-center py-12">' +
      '<div class="w-14 h-14 rounded-full bg-surface-container flex items-center justify-center mx-auto mb-4 text-on-surface-variant">' + icon(ic, 26) + "</div>" +
      '<div class="text-lg font-semibold text-on-surface">' + esc(title) + "</div>" +
      (body ? '<p class="text-sm text-on-surface-variant mt-1.5 max-w-md mx-auto">' + esc(body) + "</p>" : "") +
      (actionHtml ? '<div class="mt-6">' + actionHtml + "</div>" : "") + "</div>";
  }

  // ---- the form ---------------------------------------------------------------
  function textarea(id, label, ph, rows, hint, required) {
    return '<div><label class="' + C.label + '" for="' + id + '">' + esc(label) +
      (required ? ' <span class="text-error">*</span>' : "") + "</label>" +
      '<textarea id="' + id + '" rows="' + rows + '" placeholder="' + esc(ph) + '" class="' + C.input + ' resize-y d-info"></textarea>' +
      (hint ? '<p class="text-[11px] text-on-surface-variant mt-1">' + esc(hint) + "</p>" : "") + "</div>";
  }
  function select(id, label, opts, sel) {
    // opts: [[value, label], ...] or grouped [[groupLabel, [[value, label], ...]], ...]
    // `sel` pre-selects a value, so a default need not be listed first to be the default.
    const option = ([v, l]) =>
      '<option value="' + esc(v) + '"' + (sel != null && v === sel ? " selected" : "") + ">" + esc(l) + "</option>";
    const body = opts.map((o) => Array.isArray(o[1])
      ? '<optgroup label="' + esc(o[0]) + '">' + o[1].map(option).join("") + "</optgroup>"
      : option(o)).join("");
    return '<div><label class="' + C.label + '" for="' + id + '">' + esc(label) + "</label>" +
      '<select id="' + id + '" class="' + C.input + '">' + body + "</select></div>";
  }
  function step(n, title, body) {
    return '<li class="flex gap-3">' +
      '<span class="w-7 h-7 rounded-full bg-primary-container text-on-primary text-xs font-semibold flex items-center justify-center shrink-0">' + n + "</span>" +
      '<div><div class="text-sm font-medium text-on-surface">' + esc(title) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-0.5 leading-relaxed">' + esc(body) + "</div></div></li>";
  }
  const val = (id) => { const e = document.getElementById(id); return e ? e.value : ""; };

  function formView() {
    const left =
      '<div class="lg:col-span-2">' +
      '<div class="inline-flex items-center gap-1.5 text-xs font-medium text-primary-container bg-primary-container/10 px-2.5 py-1 rounded-full mb-4">' + icon("bolt", 14) + "Ready in about 2 minutes</div>" +
      '<h1 class="text-3xl font-bold tracking-tight text-on-surface leading-tight">Hear your AI receptionist answer real questions</h1>' +
      '<p class="text-on-surface-variant mt-3 leading-relaxed">Tell us about your clinic or business. We build a voice agent that answers only from your information, then you call it straight from your browser.</p>' +
      '<ol class="mt-7 space-y-4">' +
      step(1, "Describe your business", "Hours, services, prices, doctors, location. Plain sentences work best.") +
      step(2, "We set up your agent", "A private knowledge base and receptionist are created just for you.") +
      step(3, "Start a demo call", "Talk to it from your browser. It answers in English, Hindi, or Telugu.") + "</ol>" +
      '<div class="mt-8 p-4 rounded-xl bg-surface-container-low text-xs text-on-surface-variant leading-relaxed flex gap-2">' +
      '<span class="shrink-0 mt-0.5">' + icon("lock", 15) + "</span><span>Your demo is isolated from every other workspace, is never billed, and is deleted after 24 hours. You can delete it any time.</span></div></div>";
    const right =
      '<div class="lg:col-span-3"><div class="' + C.card + '"><div class="space-y-5">' +
      '<div><label class="' + C.label + '" for="d_name">Business or clinic name <span class="text-error">*</span></label>' +
      '<input id="d_name" maxlength="200" class="' + C.input + '" placeholder="Apex Dental Clinic" /></div>' +
      textarea("d_info", "About your business",
        "Apex Dental Clinic is on the 3rd floor, Kondapur Main Road, Hyderabad, next to HDFC Bank. We are open Monday to Saturday from 9 AM to 8 PM. We offer general dentistry, root canals, implants and braces. A consultation costs INR 300 and cleaning costs INR 1500. We accept UPI, cards and Star Health insurance.",
        7, "Write it the way you would tell a caller. Include hours, services, prices, doctors, location and policies.", true) +
      '<button type="button" id="d_more" class="inline-flex items-center gap-1 text-sm font-medium text-primary-container hover:underline">' + icon("add", 16) + "Add details by topic (optional)</button>" +
      '<div id="d_topics" class="hidden grid sm:grid-cols-2 gap-4">' + CATS.map(([k, label, ph]) => textarea("d_cat_" + k, label, ph, 3, "", false)).join("") + "</div>" +
      '<div class="grid sm:grid-cols-2 gap-4">' + select("d_lang", "Language", LANGS) + select("d_voice", "Voice", VOICES) + "</div>" +
      '<div class="grid sm:grid-cols-2 gap-4">' +
      select("d_pace", "Pace", PACES, "normal") + select("d_expr", "Expressiveness", EXPRESSIONS, "balanced") + "</div>" +
      '<p class="text-[11px] text-on-surface-variant -mt-2">How the voice delivers the words. Slower and flatter reads ' +
      "clearer on a noisy phone line; livelier sounds more human.</p>" +
      '<div><label class="' + C.label + '" for="d_greeting">Greeting (optional)</label>' +
      '<input id="d_greeting" maxlength="300" class="' + C.input + '" placeholder="Thanks for calling Apex Dental, how can I help you today?" /></div>' +
      '<div><label class="' + C.label + '" for="d_email">Your email (optional)</label>' +
      '<input id="d_email" type="email" class="' + C.input + '" placeholder="you@clinic.com" />' +
      '<p class="text-[11px] text-on-surface-variant mt-1">Only used to send you this demo link. Never shared.</p></div>' +
      '<div class="flex items-center justify-between text-xs text-on-surface-variant"><span id="d_count">0 / 20,000 characters</span><span>* required</span></div>' +
      '<div id="d_err" class="text-error text-sm min-h-[18px]"></div>' +
      '<button id="d_submit" class="' + C.btn + ' w-full justify-center py-3 text-base">' + icon("smart_toy", 18) + "Create my demo agent</button>" +
      '<p class="text-[11px] text-on-surface-variant text-center">The demo call is handled by an AI assistant. You will hear a short disclosure at the start of the call.</p>' +
      "</div></div></div>";
    app().innerHTML = shell('<div class="grid lg:grid-cols-5 gap-10 items-start">' + left + right + "</div>");

    const err = (m) => { document.getElementById("d_err").textContent = m || ""; };
    const count = () => {
      let total = 0;
      document.querySelectorAll(".d-info").forEach((t) => { total += t.value.trim().length; });
      const el = document.getElementById("d_count");
      el.textContent = total.toLocaleString("en-IN") + " / 20,000 characters";
      el.className = total > MAX_INFO ? "text-error font-medium" : "";
    };
    document.querySelectorAll(".d-info").forEach((t) => t.addEventListener("input", count));
    bind("d_more", "click", () => {
      document.getElementById("d_topics").classList.remove("hidden");
      document.getElementById("d_more").classList.add("hidden");
    });
    async function submit() {
      const name = val("d_name").trim();
      const info = val("d_info").trim();
      const cats = {};
      CATS.forEach(([k]) => { const v = val("d_cat_" + k).trim(); if (v) cats[k] = v; });
      err("");
      if (!name) { err("Please enter your business or clinic name."); return; }
      if (!info && !Object.keys(cats).length) { err("Please add some information about your business."); return; }
      const total = info.length + Object.values(cats).reduce((s, v) => s + v.length, 0);
      if (total > MAX_INFO) { err("Business information is too long. Please keep it under 20,000 characters."); return; }
      const btn = document.getElementById("d_submit");
      btn.disabled = true;
      btn.innerHTML = '<span class="material-symbols-outlined text-[18px] animate-spin">progress_activity</span>Setting up your agent…';
      try {
        const r = await request("POST", "/v1/demos", {
          business_name: name, business_information: info, categories: cats,
          language: val("d_lang"), voice: val("d_voice"),
          pace: val("d_pace"), expressiveness: val("d_expr"),
          greeting: val("d_greeting").trim() || null, contact_email: val("d_email").trim() || null,
        });
        location.hash = "#/demo/" + r.demo_session_id;
      } catch (e) {
        btn.disabled = false;
        btn.innerHTML = icon("smart_toy", 18) + "Create my demo agent";
        err(e.message || "Something went wrong. Please try again.");
      }
    }
    bind("d_submit", "click", submit);
  }

  // ---- the session page ----------------------------------------------------------
  function expiryText(s) {
    if (!s.expires_at || ["claimed", "deleted", "expired"].includes(s.status)) return "";
    const ms = new Date(s.expires_at) - new Date();
    if (ms <= 0) return "· Expired";
    const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
    return "· Expires in " + (h ? h + "h " : "") + m + "m";
  }
  function consoleHtml(s, visible) {
    const env = s.console_env || {};
    return '<div id="d_fallback" class="' + (visible ? "" : "hidden ") + 'mt-5 rounded-xl border border-outline-variant/30 bg-surface-container-low p-4">' +
      '<div class="text-sm font-medium text-on-surface">' + (visible ? "Browser calls are not enabled on this server" : "Prefer to test from a terminal?") + "</div>" +
      '<p class="text-xs text-on-surface-variant mt-1">Run the voice worker in console mode, pointed at this demo, and talk to it with your microphone:</p>' +
      '<pre class="mt-3 text-[12px] font-mono bg-surface-container-lowest border border-outline-variant/30 rounded-lg p-3 overflow-x-auto">' +
      esc("VOICEOPS_DEFAULT_ORG=" + (env.VOICEOPS_DEFAULT_ORG || "") + "\nVOICEOPS_DEFAULT_AGENT=" + (env.VOICEOPS_DEFAULT_AGENT || "") +
          "\nVOICEOPS_KB_ID=" + (env.VOICEOPS_KB_ID || "") + "\n\ncd apps/runtime\npython -m voiceops_runtime.worker console") + "</pre></div>";
  }
  function idleHtml(s) {
    return '<div class="text-center py-2">' +
      '<div class="w-20 h-20 rounded-full bg-primary-container/10 flex items-center justify-center mx-auto text-primary-container">' + icon("call", 34) + "</div>" +
      '<h2 class="text-lg font-semibold text-on-surface mt-4">Call your demo agent</h2>' +
      '<p class="text-sm text-on-surface-variant mt-1 max-w-md mx-auto">Use headphones for the best experience. You will hear a short AI disclosure first, then ask anything from your notes.</p>' +
      '<div class="flex flex-wrap justify-center gap-2 mt-4">' + SAMPLE_QUESTIONS.map((q) => '<span class="text-xs px-2.5 py-1 rounded-full bg-surface-container text-on-surface-variant">“' + esc(q) + "”</span>").join("") + "</div>" +
      (s.call_available
        ? '<button id="d_start" class="' + C.btn + ' mt-6 px-6 py-3 text-base">' + icon("mic", 20) + "Start demo call</button>" +
          '<div class="text-[11px] text-on-surface-variant mt-3">Ends automatically after ' + Math.round(s.max_call_seconds / 60) + " minutes. Your browser will ask for microphone access.</div>"
        : "") +
      "</div>";
  }
  function inCallHtml(seconds) {
    return '<div class="text-center py-2">' +
      '<div class="w-20 h-20 rounded-full bg-primary-container/10 flex items-center justify-center mx-auto text-primary-container animate-pulse">' + icon("graphic_eq", 34) + "</div>" +
      '<div id="d_status" class="text-sm font-medium text-on-surface mt-4">Connecting…</div>' +
      '<div id="d_timer" class="text-4xl font-bold text-on-surface mt-2" style="font-variant-numeric:tabular-nums">' + fmtTime(seconds) + "</div>" +
      '<div class="text-[11px] text-on-surface-variant mt-1">remaining</div>' +
      '<button id="d_end" class="mt-6 inline-flex items-center gap-1.5 bg-error text-on-error px-5 py-2.5 rounded-xl text-sm font-medium hover:opacity-90 transition-opacity">' + icon("call_end", 18) + "End call</button>" +
      // Shown only when the browser is blocking playback: without it the call looks connected
      // but is silent, which is indistinguishable from a broken agent.
      '<div id="d_unmute_wrap" class="hidden mt-4">' +
      '<button id="d_unmute" class="inline-flex items-center gap-1.5 bg-primary-container text-on-primary-container px-5 py-2.5 rounded-xl text-sm font-medium hover:opacity-90 transition-opacity">' +
      icon("volume_up", 18) + "Enable sound</button>" +
      '<p class="text-[11px] text-on-surface-variant mt-2">Your browser blocked audio until you tap.</p></div>' +
      '<div id="d_audio"></div></div>';
  }
  function endedHtml() {
    return '<div class="text-center py-2">' +
      '<div class="w-20 h-20 rounded-full bg-secondary-container/40 flex items-center justify-center mx-auto text-secondary">' + icon("check_circle", 34) + "</div>" +
      '<h2 class="text-lg font-semibold text-on-surface mt-4">Call ended</h2>' +
      '<p class="text-sm text-on-surface-variant mt-1">Thanks for trying VoiceOps. Like what you heard? Keep this demo as your workspace.</p>' +
      '<button id="d_start" class="' + C.ghost + ' mt-6">' + icon("replay", 18) + "Call again</button></div>";
  }
  // A call can end three ways and they must not look alike: the agent said goodbye, something we
  // depend on failed mid-call, or this page cannot reach VoiceOps at all.
  function failedHtml(message, code) {
    return '<div class="text-center py-2">' +
      '<div class="w-20 h-20 rounded-full bg-error/10 flex items-center justify-center mx-auto text-error">' + icon("error", 34) + "</div>" +
      '<h2 class="text-lg font-semibold text-on-surface mt-4">The call could not continue</h2>' +
      '<p class="text-sm text-on-surface-variant mt-1 max-w-sm mx-auto">' + esc(message) + "</p>" +
      (code ? '<p class="text-[11px] text-on-surface-variant mt-2 font-mono">' + esc(code) + "</p>" : "") +
      '<button id="d_start" class="' + C.ghost + ' mt-6">' + icon("replay", 18) + "Try again</button></div>";
  }
  function offlineHtml() {
    return '<div class="text-center py-2">' +
      '<div class="w-20 h-20 rounded-full bg-error/10 flex items-center justify-center mx-auto text-error">' + icon("cloud_off", 34) + "</div>" +
      '<h2 class="text-lg font-semibold text-on-surface mt-4">VoiceOps is not running</h2>' +
      '<p class="text-sm text-on-surface-variant mt-1 max-w-sm mx-auto">This page cannot reach the VoiceOps server, so calls cannot be placed. ' +
      "If you are running it yourself, start it and then retry.</p>" +
      '<p class="text-[11px] text-on-surface-variant mt-2 font-mono">.\\demo.ps1</p>' +
      '<button id="d_retry" class="' + C.ghost + ' mt-6">' + icon("refresh", 18) + "Retry</button></div>";
  }
  function fmtTime(sec) { const m = Math.floor(sec / 60), s2 = sec % 60; return m + ":" + (s2 < 10 ? "0" : "") + s2; }
  function setStatus(text) { const el = document.getElementById("d_status"); if (el) el.textContent = text; }

  function claimCard() {
    return '<div class="' + C.card + '"><div class="font-semibold text-on-surface">Keep this demo</div>' +
      '<p class="text-xs text-on-surface-variant mt-1 mb-4">Create an account and this agent becomes your workspace. It will not expire.</p>' +
      '<div class="space-y-3">' +
      '<input id="d_claim_email" type="email" class="' + C.input + '" placeholder="you@clinic.com" />' +
      '<input id="d_claim_pw" type="password" class="' + C.input + '" placeholder="Choose a password (8+ characters)" />' +
      '<div id="d_claim_err" class="text-error text-xs min-h-[16px]"></div>' +
      '<button id="d_claim" class="' + C.btn + ' w-full justify-center">' + icon("workspace_premium", 18) + "Save as my workspace</button></div></div>";
  }

  function callPanel(s) {
    // A claimed demo is the owner's workspace; this page stays their test line for it.
    if (s.status === "ready" || s.status === "claimed") {
      return '<div class="' + C.card + '"><div id="d_call">' + idleHtml(s) + "</div>" + consoleHtml(s, !s.call_available) + "</div>";
    }
    if (s.status === "failed") {
      return notice("error", "We couldn't set up this demo", s.failure_reason || "No usable business information was found.",
        '<a href="#/demo" class="' + C.btn + '">' + icon("refresh", 18) + "Try again</a>");
    }
    if (s.status === "expired") {
      return notice("schedule", "This demo has expired", "Demos are deleted 24 hours after they are created.",
        '<a href="#/demo" class="' + C.btn + '">' + icon("add", 18) + "Create a new demo</a>");
    }
    if (s.status === "deleted") {
      return notice("delete", "This demo was deleted", "All of its data has been removed.",
        '<a href="#/demo" class="' + C.btn + '">' + icon("add", 18) + "Create a new demo</a>");
    }
    return notice("progress_activity", "Setting up your demo…", "This usually takes a few seconds.", "");
  }

  function renderSession(s) {
    const st = STATUS[s.status] || ["#777587", s.status];
    const docs = (s.documents || []).map((d) =>
      '<li class="flex items-center justify-between gap-3 py-2 border-b border-outline-variant/15 last:border-0">' +
      '<span class="flex items-center gap-2 text-sm text-on-surface">' + dot(d.status === "ready" ? "#006a61" : "#ba1a1a") + esc(d.title) + "</span>" +
      '<span class="text-xs text-on-surface-variant" style="font-variant-numeric:tabular-nums">' +
      (d.status === "ready" ? d.chunk_count + (d.chunk_count === 1 ? " passage" : " passages") : "not indexed") + "</span></li>").join("");
    const header =
      '<div class="flex flex-wrap items-start justify-between gap-4 mb-8"><div>' +
      '<div class="text-xs font-medium text-on-surface-variant uppercase tracking-wide">Your demo agent</div>' +
      '<h1 class="text-2xl font-bold tracking-tight text-on-surface mt-1">' + esc(s.business_name) + "</h1>" +
      '<div class="flex flex-wrap items-center gap-2 mt-2 text-sm">' +
      '<span class="inline-flex items-center gap-1.5 font-medium" style="color:' + st[0] + '">' + dot(st[0]) + esc(st[1]) + "</span>" +
      '<span class="text-on-surface-variant" id="d_expiry">' + esc(expiryText(s)) + "</span></div></div>" +
      '<a href="#/demo" class="' + C.ghost + ' text-sm">' + icon("add", 16) + "New demo</a></div>";
    const side =
      '<div class="' + C.card + '"><div class="font-semibold text-on-surface">What your agent knows</div>' +
      '<p class="text-xs text-on-surface-variant mt-1 mb-3">Answers come only from these notes.</p>' +
      "<ul>" + (docs || '<li class="text-sm text-on-surface-variant">Nothing indexed.</li>') + "</ul></div>" +
      (s.status === "ready" ? claimCard() : "") +
      (s.status === "ready" || s.status === "failed"
        ? '<div class="text-center"><button id="d_delete" class="text-xs text-on-surface-variant hover:text-error hover:underline">Delete this demo and its data now</button></div>'
        : "");
    app().innerHTML = shell(header +
      '<div class="grid lg:grid-cols-5 gap-6 items-start"><div class="lg:col-span-3">' + callPanel(s) + "</div>" +
      '<div class="lg:col-span-2 space-y-4">' + side + "</div></div>");
    bindSession(s);
  }

  function bindStart(s) { bind("d_start", "click", () => startCall(s)); }

  function bindSession(s) {
    bindStart(s);
    bind("d_delete", "click", async () => {
      if (!window.confirm("Delete this demo and all of its data now?")) return;
      try { await hangUp(); await request("DELETE", "/v1/demos/" + s.demo_session_id); toast("Demo deleted."); sessionView(s.demo_session_id); }
      catch (e) { toast(e.message, "error"); }
    });
    bind("d_claim", "click", async () => {
      const email = val("d_claim_email").trim(), pw = val("d_claim_pw");
      const errEl = document.getElementById("d_claim_err");
      errEl.textContent = "";
      if (!email || pw.length < 8) { errEl.textContent = "Enter your email and a password of at least 8 characters."; return; }
      try {
        const r = await request("POST", "/v1/demos/" + s.demo_session_id + "/claim", { email, password: pw });
        await hangUp();
        setAuth(r.access_token, r.organization_id, email, "owner", s.business_name);
        toast("Welcome! Your demo is now your workspace.");
        location.hash = "#/agents";
      } catch (e) { errEl.textContent = e.message; }
    });
    clearTimers();
    timers.push(setInterval(() => { const el = document.getElementById("d_expiry"); if (el) el.textContent = expiryText(s); }, 30000));
  }

  function loadSdk() {
    if (window.LivekitClient) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const sc = document.createElement("script");
      sc.src = SDK_URL;
      sc.onload = () => (window.LivekitClient ? resolve() : reject(new Error("Call library failed to initialise.")));
      sc.onerror = () => reject(new Error("Could not load the call library. Check your connection and try again."));
      document.head.appendChild(sc);
    });
  }

  function startCountdown(seconds, onDone) {
    let left = seconds;
    const tick = setInterval(() => {
      left -= 1;
      const el = document.getElementById("d_timer");
      if (el) el.textContent = fmtTime(Math.max(0, left));
      if (left <= 0) { clearInterval(tick); onDone(); }
    }, 1000);
    timers.push(tick);
  }

  async function startCall(s) {
    const host = document.getElementById("d_call");
    if (!host) return;
    let grant;
    try {
      grant = await request("POST", "/v1/demos/" + s.demo_session_id + "/call-token");
    } catch (e) {
      if (e.status === 503) {
        const fb = document.getElementById("d_fallback");
        if (fb) fb.classList.remove("hidden");
        toast("Browser calls are not enabled on this server. See the console option below.", "error");
      } else if (e.status === 410 || e.status === 409) {
        toast(e.message, "error");
        sessionView(s.demo_session_id);
      } else if (!e.status) {
        // fetch itself failed: the server is not answering, so say that rather than "try again".
        host.innerHTML = offlineHtml();
        bind("d_retry", "click", () => sessionView(s.demo_session_id));
      } else {
        toast(e.message || "Could not start the call.", "error");
      }
      return;
    }
    let ending = false;
    const finish = async () => {
      // Hanging up is the one action that must never appear to do nothing, so the screen changes
      // on the click itself rather than after the room has been told. A second press while the
      // first is still settling must not restart any of this.
      if (ending) return;
      ending = true;
      if (!document.getElementById("d_call")) return;
      host.innerHTML = endedHtml();
      bindStart(s);
      await hangUp();
      if (!document.getElementById("d_call")) return;
      // The verdict is only written when the worker shuts the call down, which lands a moment
      // after the browser leaves the room - so give it a few seconds before believing "completed".
      for (let i = 0; i < 6; i += 1) {
        // If the guest has already started another call, this verdict is about the previous one
        // and must not paint over the call they are on now.
        if (activeRoom) return;
        let last;
        try {
          last = await request("GET", "/v1/demos/" + s.demo_session_id + "/last-call");
        } catch (e) {
          if (e.status) return;              // the server answered, it just has nothing to add
          if (!document.getElementById("d_call")) return;
          host.innerHTML = offlineHtml();    // could not reach VoiceOps at all
          bind("d_retry", "click", () => sessionView(s.demo_session_id));
          return;
        }
        if (activeRoom || !document.getElementById("d_call")) return;
        if (last && last.status === "failed") {
          host.innerHTML = failedHtml(last.message, last.code);
          bindStart(s);
          return;
        }
        if (!last || last.status !== "in_progress") return;
        await new Promise((r) => setTimeout(r, 1000));
      }
    };
    host.innerHTML = inCallHtml(grant.max_call_seconds);
    bind("d_end", "click", finish);
    try {
      await loadSdk();
      const LK = window.LivekitClient;
      const room = new LK.Room({ adaptiveStream: true, dynacast: true });
      activeRoom = room;
      // Browsers only play audio that can be traced to a user gesture. When the gesture has gone
      // stale - the token request and SDK download happen between the click and the connect -
      // playback is refused and LiveKit reports canPlaybackAudio === false. Surface that instead
      // of leaving a silent call on screen.
      let agentIsIn = false;
      const refreshAudioGate = () => {
        const blocked = room.canPlaybackAudio === false;
        const wrap = document.getElementById("d_unmute_wrap");
        if (wrap) wrap.classList.toggle("hidden", !blocked);
        // Playback often unblocks a moment after connecting; put the ordinary line back when it
        // does, or the call reads as broken while the agent is talking perfectly well.
        setStatus(blocked
          ? "Tap “Enable sound” to hear your agent."
          : (agentIsIn ? "Your agent has joined. Say hello!" : "Connected. Your agent is joining…"));
      };
      room.on(LK.RoomEvent.AudioPlaybackStatusChanged, refreshAudioGate);
      room.on(LK.RoomEvent.TrackSubscribed, (track) => {
        if (track.kind !== "audio") return;
        const el = track.attach();
        el.autoplay = true;
        el.playsInline = true;
        const holder = document.getElementById("d_audio");
        if (holder) holder.appendChild(el);
        // An element appended after playback was refused stays paused until asked again.
        if (el.play) Promise.resolve(el.play()).catch(refreshAudioGate);
      });
      let agentJoined = false;
      // "Enable sound" is the more urgent message; never let a routine status line bury it.
      const setCallStatus = (text) => { if (room.canPlaybackAudio !== false) setStatus(text); };
      room.on(LK.RoomEvent.ParticipantConnected, () => {
        agentJoined = true; agentIsIn = true;
        setCallStatus("Your agent has joined. Say hello!");
      });
      room.on(LK.RoomEvent.Disconnected, () => { if (activeRoom === room) finish(); });
      await room.connect(grant.ws_url, grant.token);
      try { await room.startAudio(); } catch (e) { /* reported by refreshAudioGate below */ }
      refreshAudioGate();
      bind("d_unmute", "click", async () => {
        try { await room.startAudio(); } catch (e) { /* the gate stays up and can be tapped again */ }
        document.querySelectorAll("#d_audio audio").forEach((el) => {
          if (el.play) Promise.resolve(el.play()).catch(() => {});
        });
        refreshAudioGate();
        if (room.canPlaybackAudio !== false) setStatus("Your agent has joined. Say hello!");
      });
      await room.localParticipant.setMicrophoneEnabled(true);
      if (room.remoteParticipants && room.remoteParticipants.size) { agentJoined = true; agentIsIn = true; }
      setCallStatus(agentJoined ? "Your agent has joined. Say hello!" : "Connected. Your agent is joining…");
      // The agent normally joins within 2-3 seconds. If nothing has joined after 25 s the voice
      // worker is down or unreachable: say so and end the call instead of counting down in silence.
      setTimeout(() => {
        if (activeRoom !== room || agentJoined) return;
        setStatus("The agent could not join this call.");
        hangUp().then(() => {
          if (!document.getElementById("d_call")) return;
          // Nothing ever answered, so there is no call record to explain it: name the cause here.
          host.innerHTML = failedHtml(
            "No voice agent picked up this call. The agent worker is not running or cannot reach LiveKit.",
            "agent_not_running");
          bindStart(s);
        });
      }, 25000);
      startCountdown(grant.max_call_seconds, finish);
    } catch (e) {
      await hangUp();
      host.innerHTML = idleHtml(s);
      bindStart(s);
      toast(e.message || "Could not start the call. Please allow microphone access and try again.", "error");
    }
  }

  async function sessionView(id) {
    app().innerHTML = shell('<div class="flex items-center gap-2 text-sm text-on-surface-variant">' + icon("progress_activity", 18) + " Loading your demo…</div>");
    let s;
    try { s = await request("GET", "/v1/demos/" + encodeURIComponent(id)); }
    catch (e) {
      app().innerHTML = shell(notice("search_off", "Demo not found", "This demo link is invalid, or the demo was removed.",
        '<a href="#/demo" class="' + C.btn + '">' + icon("add", 18) + "Create a new demo</a>"));
      return;
    }
    renderSession(s);
  }

  views.demo = async function (params) {
    if (params && params[0]) return sessionView(params[0]);
    return formView();
  };
})();

/* ---- Performance (response latency analytics) ---------------------------- */
(function () {
  // Reads GET /v1/analytics/latency: per-turn timing recorded by the voice worker, grouped by
  // configuration, agent, model and tool, against the 1 s time-to-first-audio target.
  const V = window.__vo;
  const { api, esc, C, views, layout, app, icon } = V;

  const RANGES = [["today", "Today"], ["7d", "Last 7 days"], ["30d", "Last 30 days"]];
  let range = localStorage.getItem("vo_an_range") || "7d";
  if (!RANGES.some(([k]) => k === range)) range = "7d";
  let agentId = "";

  // Stage colours were validated together (dataviz palette checker) in this order.
  const STAGE_COLOR = { transcript_delay_ms: "#0891b2", ttft_ms: "#c2410c", tool_ms: "#ca8a04", tts_ttfb_ms: "#7c3aed", unattributed_ms: "#15803d" };
  const STAGE_HINT = {
    transcript_delay_ms: "From the caller's last word until the speech-to-text service returned the sentence.",
    ttft_ms: "From sending the question to the model until its first word came back.",
    tool_ms: "Knowledge lookups and tool calls made while answering.",
    tts_ttfb_ms: "From the first text reaching the voice service until its first audio.",
    unattributed_ms: "Mostly the model writing its first clause, plus playout to the caller.",
  };

  const CARD = "bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-6 shadow-sm h-full flex flex-col min-w-0";
  const TH = "text-left px-3 py-2.5 text-[11px] font-medium uppercase tracking-wide text-on-surface-variant/70 border-b border-outline-variant/30 whitespace-nowrap";
  const TD = "px-3 py-3 text-sm align-middle";
  const ms = (v) => (v == null ? "—" : Number(v).toLocaleString("en-IN") + " ms");
  const sec = (v) => (v == null ? "—" : (v / 1000).toFixed(2) + " s");
  const grade = (v) => (v == null ? "text-on-surface-variant" : (v <= 1000 ? "text-secondary" : (v <= 2000 ? "text-[#b45309]" : "text-error")));
  const gradeDot = (v) => (v == null ? "#c7c4d8" : (v <= 1000 ? "#059669" : (v <= 2000 ? "#ca8a04" : "#dc2626")));
  function fmtWhen(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return isNaN(d) ? String(iso).slice(0, 16) : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" }) + ", " +
      d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true });
  }
  function cardHead(title, sub, right) {
    return '<div class="flex items-start justify-between gap-4 mb-5"><div class="min-w-0"><h2 class="font-semibold text-on-surface text-[15px] leading-tight">' + esc(title) + "</h2>" +
      (sub ? '<div class="text-xs text-on-surface-variant mt-1">' + esc(sub) + "</div>" : "") + "</div>" + (right || "") + "</div>";
  }
  const tableWrap = (head, rows) => '<div class="overflow-x-auto -mx-3 flex-1"><table class="w-full"><thead><tr>' + head + '</tr></thead><tbody class="divide-y divide-outline-variant/15">' + rows + "</tbody></table></div>";
  const th = (h, right) => '<th class="' + TH + (right ? " text-right" : "") + '">' + h + "</th>";
  const tdn = (v, extra) => '<td class="' + TD + ' tabular-nums text-right whitespace-nowrap ' + (extra || "") + '">' + v + "</td>";

  // ---- header ----------------------------------------------------------------
  function header(agents) {
    const sel = '<select id="an_agent" class="rounded-xl border border-outline-variant/60 bg-surface px-3 py-2 text-sm outline-none focus:border-primary-container">' +
      '<option value="">All agents</option>' + (agents || []).map((a) => '<option value="' + esc(a.id) + '"' + (a.id === agentId ? " selected" : "") + ">" + esc(a.name) + "</option>").join("") + "</select>";
    return '<div class="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 mb-6"><div class="min-w-0">' +
      '<div class="text-[11px] font-semibold uppercase tracking-[.12em] text-on-surface-variant/70">Performance</div>' +
      '<h1 class="text-2xl font-semibold tracking-tight text-on-surface mt-1">How fast the receptionist answers</h1>' +
      '<p class="text-sm text-on-surface-variant mt-1">Time from the moment the receptionist hears the caller stop (about 0.3 s after their last word) to its first sound, and where that time goes. Target: under 1 second.</p></div>' +
      '<div class="flex flex-wrap items-center gap-2 shrink-0">' +
      '<div class="inline-flex items-center bg-surface-container rounded-xl p-1 gap-0.5" role="group" aria-label="Time period">' +
      RANGES.map(([k, l]) => '<button data-range="' + k + '" class="an-range px-3.5 py-1.5 rounded-lg text-sm font-medium transition-all ' +
        (k === range ? "bg-surface-container-lowest text-on-surface shadow-sm" : "text-on-surface-variant hover:text-on-surface") + '">' + l + "</button>").join("") + "</div>" +
      sel + "</div></div>";
  }

  // ---- tiles -----------------------------------------------------------------
  function tile(label, valueHtml, sub, ic, tint) {
    return '<div class="bg-surface-container-lowest border border-outline-variant/30 rounded-2xl p-5 shadow-sm flex flex-col gap-3 min-w-0">' +
      '<div class="flex items-center gap-2 text-[13px] text-on-surface-variant"><span style="color:' + tint + '">' + icon(ic, 18) + "</span>" + esc(label) + "</div>" +
      '<div class="text-[2rem] font-bold leading-none tracking-tight tabular-nums">' + valueHtml + "</div>" +
      '<div class="text-xs text-on-surface-variant leading-relaxed">' + sub + "</div></div>";
  }
  function tiles(d) {
    const t = d.ttfa || {};
    const under = t.under_target_pct;
    return '<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-5 mb-6">' +
      tile("Typical wait (median)", '<span class="' + grade(t.p50) + '">' + sec(t.p50) + "</span>", "Half of all answers started sooner than this. Target 1.00 s.", "timer", "#4f46e5") +
      tile("Slow turns (95th percentile)", '<span class="' + grade(t.p95) + '">' + sec(t.p95) + "</span>", "Only 1 in 20 answers took longer. Slowest: " + sec(t.max) + ".", "hourglass_top", "#b45309") +
      tile("Under 1 second", (under == null ? "—" : under + '<span class="text-base font-medium text-on-surface-variant ml-1">%</span>'), "Share of turns where the caller heard the agent within a second.", "speed", "#006a61") +
      tile("Turns measured", Number(d.turns || 0).toLocaleString("en-IN"), "across " + Number(d.calls || 0).toLocaleString("en-IN") + " call" + (d.calls === 1 ? "" : "s") + " in this period", "forum", "#3130c0") +
      "</div>";
  }

  // ---- stage profile -----------------------------------------------------------
  function stagesCard(d) {
    const st = (d.stages || []).filter((s) => s.p50 != null);
    const total = st.reduce((s, x) => s + x.p50, 0);
    if (!st.length || !total) return '<div class="' + CARD + '">' + cardHead("Where a typical turn goes", "Median time in each stage") + '<div class="text-sm text-on-surface-variant py-6 text-center">No stage data yet.</div></div>';
    const bar = '<div class="flex h-4 rounded-full overflow-hidden" style="gap:2px">' + st.map((s) =>
      '<div title="' + esc(s.label + ": " + s.p50 + " ms") + '" style="width:' + (s.p50 / total * 100) + "%;min-width:3px;background:" + STAGE_COLOR[s.key] + '"></div>').join("") + "</div>";
    const rows = st.map((s) => '<div class="py-2.5 first:pt-0 last:pb-0 flex items-start gap-3">' +
      '<span class="mt-1.5 shrink-0" style="width:10px;height:10px;border-radius:2px;background:' + STAGE_COLOR[s.key] + '"></span>' +
      '<div class="min-w-0 flex-1"><div class="flex items-baseline justify-between gap-3"><span class="text-sm text-on-surface">' + esc(s.label) + "</span>" +
      '<span class="text-sm tabular-nums shrink-0"><span class="font-semibold text-on-surface">' + ms(s.p50) + '</span> <span class="text-on-surface-variant">· p95 ' + ms(s.p95) + "</span></span></div>" +
      '<div class="text-[11px] text-on-surface-variant mt-0.5">' + esc(STAGE_HINT[s.key] || "") + "</div></div></div>").join("");
    return '<div class="' + CARD + '">' + cardHead("Where a typical turn goes", "Median time in each stage; together they make up the wait", '<span class="text-sm font-semibold tabular-nums">' + ms(total) + "</span>") +
      bar + '<div class="mt-5 divide-y divide-outline-variant/15">' + rows + "</div>" +
      '<div class="text-[11px] text-on-surface-variant mt-4 pt-3 border-t border-outline-variant/15">The biggest segment is where a change pays off most. A faster model shrinks the orange and green parts; better end-of-speech settings shrink the blue one.</div></div>';
  }

  // ---- series chart --------------------------------------------------------------
  function seriesCard(d) {
    return '<div class="' + CARD + '">' + cardHead("Wait time over " + (range === "today" ? "the day" : "time"), "Median and 95th percentile per " + (range === "today" ? "hour" : "day") + ", against the 1 s target") +
      '<div class="flex flex-wrap gap-x-5 gap-y-1.5 mb-4 text-xs text-on-surface-variant">' +
      '<span class="inline-flex items-center gap-1.5"><span style="width:12px;height:2px;background:#4f46e5"></span>Median</span>' +
      '<span class="inline-flex items-center gap-1.5"><span style="width:12px;height:2px;background:#ca8a04"></span>95th percentile</span>' +
      '<span class="inline-flex items-center gap-1.5"><span style="width:12px;height:0;border-top:2px dashed #464555"></span>Target 1 s</span></div>' +
      '<div id="an_chart" class="relative flex-1 min-h-[220px]"></div></div>';
  }
  function renderSeries(series) {
    const host = document.getElementById("an_chart");
    if (!host) return;
    const W = Math.max(320, host.clientWidth || 800), H = Math.max(220, Math.min(360, host.clientHeight || 220));
    const padL = 42, padR = 10, padT = 12, padB = 28;
    const n = series.length;
    const vals = series.flatMap((s) => [s.p50, s.p95]).filter((v) => v != null);
    const maxV = Math.max(1500, ...vals);
    const step = maxV > 4000 ? 2000 : (maxV > 2000 ? 1000 : 500);
    const yMax = Math.ceil(maxV / step) * step;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const x = (i) => padL + (n <= 1 ? plotW / 2 : (i * plotW) / (n - 1));
    const y = (v) => padT + (1 - v / yMax) * plotH;
    const f = (v) => v.toFixed(1);
    let s = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" class="block" style="max-width:100%" role="img" aria-label="Time to first audio over time">';
    for (let v = 0; v <= yMax + 1e-9; v += step) {
      s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + f(y(v)) + '" y2="' + f(y(v)) + '" stroke="#e8ecf5"/>';
      s += '<text x="' + (padL - 8) + '" y="' + f(y(v) + 3.5) + '" text-anchor="end" font-size="11" fill="#8a8ba0" style="font-variant-numeric:tabular-nums">' + (v / 1000).toFixed(1) + "s</text>";
    }
    s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + f(y(1000)) + '" y2="' + f(y(1000)) + '" stroke="#464555" stroke-width="1.5" stroke-dasharray="5 4"/>';
    const lstep = n <= 8 ? 1 : Math.ceil(n / Math.max(3, Math.floor(plotW / 64)));
    series.forEach((b, i) => {
      if (i !== n - 1 && (i % lstep !== 0 || x(i) > x(n - 1) - 50)) return;
      s += '<text x="' + f(x(i)) + '" y="' + (H - 8) + '" text-anchor="' + (i === 0 ? "start" : (i === n - 1 ? "end" : "middle")) + '" font-size="11" fill="#8a8ba0">' + esc(b.label) + "</text>";
    });
    [["p95", "#ca8a04"], ["p50", "#4f46e5"]].forEach(([k, color]) => {
      const pts = series.map((b, i) => (b[k] == null ? null : [x(i), y(Math.min(b[k], yMax))]));
      let d = "", pen = false;
      pts.forEach((p) => { if (!p) { pen = false; return; } d += (pen ? "L" : "M") + f(p[0]) + " " + f(p[1]); pen = true; });
      if (d) s += '<path d="' + d + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
      pts.forEach((p) => { if (p) s += '<circle cx="' + f(p[0]) + '" cy="' + f(p[1]) + '" r="3.5" fill="' + color + '" stroke="#ffffff" stroke-width="1.5"><title>' + esc(k === "p50" ? "median" : "95th pct") + "</title></circle>"; });
    });
    s += "</svg>";
    host.innerHTML = s;
  }

  // ---- tables ------------------------------------------------------------------
  function cfgDesc(c) {
    if (!c || !Object.keys(c).length) return '<span class="text-on-surface-variant">settings not recorded</span>';
    const parts = [];
    if (c.llm_model) parts.push(esc(c.llm_model));
    if (c.stt_model) parts.push(esc(c.stt_model) + (c.stt_high_vad_sensitivity ? " · fast end-of-speech" : ""));
    if (c.turn_detection) parts.push(esc(c.turn_detection) + " · " + esc(c.vad_min_silence) + " s silence");
    if (c.tts_chunking) parts.push(esc(c.tts_chunking) + " chunks · buffer " + esc(c.tts_min_buffer));
    if (c.knowledge_prefetch != null) parts.push("prefetch " + (c.knowledge_prefetch ? "on" : "off"));
    if (c.ack_filler) parts.push("acknowledgement on");
    return parts.join('<span class="text-on-surface-variant/50"> · </span>');
  }
  function configCard(d) {
    const rows = (d.by_config || []).map((r) =>
      '<tr><td class="' + TD + '"><div class="text-sm">' + cfgDesc(r.config) + '</div><div class="text-[11px] text-on-surface-variant mt-0.5 font-mono">' + esc(r.config_key) + " · last used " + esc(fmtWhen(r.last_seen)) + "</div></td>" +
      tdn(r.turns) + tdn('<span class="font-semibold ' + grade(r.p50) + '">' + ms(r.p50) + "</span>") + tdn(ms(r.p95)) + tdn(r.under_target_pct == null ? "—" : r.under_target_pct + "%") + tdn(ms(r.ttft_p50)) + "</tr>").join("");
    return '<div class="' + CARD + '">' + cardHead("Results by configuration", "Compare settings: which worker configuration answered fastest") +
      (rows ? tableWrap(th("Settings") + th("Turns", 1) + th("Median", 1) + th("p95", 1) + th("Under 1 s", 1) + th("Model first token", 1), rows)
        : '<div class="text-sm text-on-surface-variant py-6 text-center">No turns recorded yet.</div>') + "</div>";
  }
  function agentsCard(d) {
    const rows = (d.by_agent || []).map((r) =>
      '<tr><td class="' + TD + '"><a href="#/agents/' + esc(r.agent_id) + '" class="font-medium hover:underline">' + esc(r.name) + "</a></td>" +
      tdn(r.calls) + tdn(r.turns) + tdn('<span class="font-semibold ' + grade(r.p50) + '">' + ms(r.p50) + "</span>") + tdn(ms(r.p95)) + tdn(r.under_target_pct == null ? "—" : r.under_target_pct + "%") + "</tr>").join("");
    return '<div class="' + CARD + '">' + cardHead("By agent", "Each receptionist's response time") +
      (rows ? tableWrap(th("Agent") + th("Calls", 1) + th("Turns", 1) + th("Median", 1) + th("p95", 1) + th("Under 1 s", 1), rows)
        : '<div class="text-sm text-on-surface-variant py-6 text-center">No turns recorded yet.</div>') + "</div>";
  }
  function modelsCard(d) {
    const rows = (d.models || []).map((r) =>
      '<tr><td class="' + TD + '"><div class="font-medium break-all">' + esc(r.model) + '</div><div class="text-[11px] text-on-surface-variant">' + r.turns + " turn" + (r.turns === 1 ? "" : "s") + " · p95 first token " + ms(r.ttft.p95) + "</div></td>" +
      tdn(ms(r.ttft.p50)) + tdn(r.tokens_per_second_p50 == null ? "—" : r.tokens_per_second_p50 + " tok/s") + tdn('<span class="font-semibold ' + grade(r.ttfa.p50) + '">' + ms(r.ttfa.p50) + "</span>") + "</tr>").join("");
    return '<div class="' + CARD + '">' + cardHead("Language models", "First-token latency and writing speed per model") +
      (rows ? tableWrap(th("Model") + th("First token", 1) + th("Speed", 1) + th("First audio", 1), rows)
        : '<div class="text-sm text-on-surface-variant py-6 text-center">No model timings yet.</div>') + "</div>";
  }
  function toolsCard(d) {
    const rows = (d.tools || []).map((r) =>
      '<tr><td class="' + TD + '"><div class="font-medium">' + esc(r.name) + '</div><div class="text-[11px] text-on-surface-variant">' + (r.source === "gateway" ? "tool gateway" : "in-call lookup") + "</div></td>" +
      tdn(r.runs) + tdn(ms(r.p50)) + tdn(ms(r.p95)) + tdn(r.failed ? '<span class="text-error font-medium">' + r.failed + " (" + r.failure_pct + "%)</span>" : "0") + "</tr>").join("");
    return '<div class="' + CARD + '">' + cardHead("Tools and lookups", "Slow or failing tools hold up the answer") +
      (rows ? tableWrap(th("Tool") + th("Runs", 1) + th("Median", 1) + th("p95", 1) + th("Failed", 1), rows)
        : '<div class="text-sm text-on-surface-variant py-6 text-center">No tool runs in this period.</div>') + "</div>";
  }
  function slowestCard(d) {
    const rows = (d.slowest || []).map((r) =>
      '<a href="#/calls/' + esc(r.call_id) + '" class="flex items-center gap-3 py-3 px-2 -mx-2 rounded-xl hover:bg-surface-container/40 border-b border-outline-variant/15 last:border-0">' +
      '<span class="w-2.5 h-2.5 rounded-full shrink-0" style="background:' + gradeDot(r.ttfa_ms) + '"></span>' +
      '<div class="min-w-0 flex-1"><div class="text-sm text-on-surface truncate">' + esc(r.caller_said || "Turn " + r.turn) + "</div>" +
      '<div class="text-[11px] text-on-surface-variant mt-0.5">' + esc(r.agent) + " · " + esc(fmtWhen(r.when)) + " · transcript " + ms(r.transcript_delay_ms) + " · first token " + ms(r.ttft_ms) + " · speech " + ms(r.tts_ttfb_ms) + "</div></div>" +
      '<span class="text-sm font-semibold tabular-nums shrink-0 ' + grade(r.ttfa_ms) + '">' + sec(r.ttfa_ms) + "</span></a>").join("");
    return '<div class="' + CARD + '">' + cardHead("Slowest turns", "Open one to see the whole call") +
      (rows ? '<div class="flex-1">' + rows + "</div>" : '<div class="text-sm text-on-surface-variant py-6 text-center">Nothing to show yet.</div>') + "</div>";
  }

  function emptyState() {
    return '<div class="' + C.card + ' text-center py-14 max-w-xl mx-auto">' +
      '<div class="text-primary-container mb-3">' + icon("speed", 40) + "</div>" +
      '<div class="text-lg font-medium">No response timings yet</div>' +
      '<p class="text-sm text-on-surface-variant mt-2 leading-relaxed">The voice worker records timing for every caller turn from the moment it runs the current build. Make a call, or a demo call, and this page fills in: how long callers wait, where the time goes, and which settings answer fastest.</p>' +
      '<a href="#/demo" class="' + C.ghost + ' text-sm mt-5">' + icon("call", 17) + "Make a demo call</a></div>";
  }

  // ---- page ----------------------------------------------------------------------
  views.analytics = async function () {
    let agents = [];
    try { agents = await api("/v1/agents"); } catch (e) {}
    const shell = (body) => layout("analytics", header(agents) + '<div id="an" class="text-on-surface-variant text-sm">' + body + "</div>");
    app().innerHTML = shell("Loading…");
    bindHeader();
    let d;
    try { d = await api("/v1/analytics/latency?range=" + range + (agentId ? "&agent_id=" + encodeURIComponent(agentId) : "")); }
    catch (e) { document.getElementById("an").innerHTML = '<div class="' + C.card + ' text-sm text-error">' + esc(e.message) + "</div>"; return; }
    const host = document.getElementById("an");
    if (!d.turns) { host.innerHTML = emptyState(); return; }
    const grid = (cols) => '<div class="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">' + cols.map(([span, html]) => '<div class="lg:col-span-' + span + ' min-w-0">' + html + "</div>").join("") + "</div>";
    host.innerHTML = tiles(d) +
      grid([[7, seriesCard(d)], [5, stagesCard(d)]]) +
      '<div class="mb-6">' + configCard(d) + "</div>" +
      grid([[7, agentsCard(d)], [5, modelsCard(d)]]) +
      grid([[6, toolsCard(d)], [6, slowestCard(d)]]);
    // Measure after layout, and again whenever the card changes size.
    requestAnimationFrame(() => renderSeries(d.series || []));
    watchResize(d.series || []);
  };

  let resizeObs = null;
  function watchResize(series) {
    if (resizeObs) { resizeObs.disconnect(); resizeObs = null; }
    const host = document.getElementById("an_chart");
    if (!host || !window.ResizeObserver) return;
    let lastW = host.clientWidth, lastH = host.clientHeight;
    resizeObs = new ResizeObserver(() => {
      const w = host.clientWidth, h = host.clientHeight;
      if (Math.abs(w - lastW) > 8 || Math.abs(h - lastH) > 8) { lastW = w; lastH = h; renderSeries(series); }
    });
    resizeObs.observe(host);
  }

  function bindHeader() {
    document.querySelectorAll(".an-range").forEach((b) => b.addEventListener("click", () => {
      range = b.dataset.range; localStorage.setItem("vo_an_range", range); views.analytics();
    }));
    const sel = document.getElementById("an_agent");
    if (sel) sel.addEventListener("change", () => { agentId = sel.value; views.analytics(); });
  }
})();
