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
  };
  const app = () => document.getElementById("app");

  function setAuth(token, org, email, role) {
    state.token = token; state.org = org; state.email = email; state.role = role || "";
    localStorage.setItem("vo_token", token);
    localStorage.setItem("vo_org", org);
    localStorage.setItem("vo_email", email || "");
    localStorage.setItem("vo_role", role || "");
  }
  function clearAuth() {
    state.token = state.org = state.email = state.role = null;
    ["vo_token", "vo_org", "vo_email", "vo_role"].forEach((k) => localStorage.removeItem(k));
  }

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
    card: "bg-surface-container-lowest border border-outline-variant/40 rounded-xl p-5",
    btn: "inline-flex items-center gap-1.5 bg-primary-container text-on-primary px-4 py-2 rounded-lg text-sm font-medium hover:bg-primary transition-colors disabled:opacity-50",
    ghost: "inline-flex items-center gap-1.5 border border-outline-variant/60 px-4 py-2 rounded-lg text-sm hover:bg-surface-container transition-colors",
    input: "w-full rounded-lg border border-outline-variant bg-surface px-3 py-2 text-sm outline-none focus:border-primary-container focus:ring-1 focus:ring-primary-container",
    label: "block text-xs font-medium text-on-surface-variant mb-1",
    th: "text-left px-3 py-2 text-xs font-medium text-on-surface-variant border-b border-outline-variant/40",
    td: "px-3 py-2 text-sm border-b border-outline-variant/20",
    h1: "text-2xl font-semibold text-on-surface",
    pill: "inline-block px-2 py-0.5 rounded-full text-xs bg-surface-container",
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
    ["knowledge", "Knowledge", "menu_book"],
    ["tools", "Tools", "build"],
    ["numbers", "Phone Numbers", "dialpad"],
    ["billing", "Billing", "receipt_long"],
    ["settings", "Settings", "settings"],
  ];

  function layout(active, contentHtml) {
    const nav = NAV.map(([k, label, ic]) => {
      const on = k === active;
      return (
        '<a href="#/' + k + '" class="flex items-center gap-3 px-3 py-2 rounded-lg text-sm ' +
        (on ? "bg-primary-container text-on-primary" : "text-on-surface-variant hover:bg-surface-container") +
        '">' + icon(ic, 20) + "<span>" + label + "</span></a>"
      );
    }).join("");
    return (
      '<div class="flex min-h-screen">' +
      '<aside class="w-[260px] shrink-0 border-r border-outline-variant/40 bg-surface-container-lowest flex flex-col">' +
      '<div class="p-4 flex items-center gap-2 border-b border-outline-variant/40">' +
      '<span class="material-symbols-outlined text-primary-container" style="font-variation-settings:\'FILL\' 1">graphic_eq</span>' +
      '<span class="font-bold text-lg">VoiceOps</span></div>' +
      '<nav class="p-3 space-y-1 flex-1">' + nav + "</nav>" +
      '<div class="p-3 border-t border-outline-variant/40 text-xs text-on-surface-variant">' +
      '<div class="truncate">' + esc(state.email || "") + "</div>" +
      '<div class="mt-0.5"><span class="' + C.pill + '">' + esc(state.role || "member") + "</span></div>" +
      '<button id="logout" class="' + C.ghost + ' w-full mt-3 justify-center">' + icon("logout", 18) + "Sign out</button>" +
      "</div></aside>" +
      '<main class="flex-1 overflow-auto bg-background"><div class="w-full px-8 py-6 max-w-[1500px]">' + contentHtml + "</div></main>" +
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

    if (!state.token && !isAuthView) { location.hash = "#/login"; return; }
    if (state.token && isAuthView) { location.hash = "#/overview"; return; }

    const view = views[name] || views.overview;
    try {
      await view(parts.slice(1));
      if (state.token) bind("logout", "click", () => { clearAuth(); location.hash = "#/login"; });
    } catch (e) {
      toast(e.message || "Something went wrong", "error");
    }
  }

  window.addEventListener("hashchange", route);
  window.addEventListener("DOMContentLoaded", route);

  // expose for view modules appended below
  window.__vo = { state, api, esc, fmtDur, fmtDate, icon, toast, C, metric, layout,
    pageHeader, bind, views, setAuth, clearAuth, app };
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
      'No account? <a href="#/signup" class="text-primary-container font-medium hover:underline">Create workspace</a>'
    );
    async function submit() {
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      document.getElementById("err").textContent = "";
      try {
        const r = await api("/v1/auth/login", { method: "POST", body: { email, password } });
        setAuth(r.access_token, r.organization_id, email, "");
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
      'Already have one? <a href="#/login" class="text-primary-container font-medium hover:underline">Sign in</a>'
    );
    async function submit() {
      const organization_name = document.getElementById("org").value.trim();
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      document.getElementById("err").textContent = "";
      try {
        const r = await api("/v1/auth/signup", {
          method: "POST", body: { organization_name, email, password } });
        setAuth(r.access_token, r.organization_id, email, "owner");
        location.hash = "#/overview";
      } catch (e) { document.getElementById("err").textContent = e.message; }
    }
    bind("submit", "click", submit);
  };
})();

/* ---- Overview (business operations dashboard) --------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, fmtDur, fmtDate, bind, icon } = V;

  let curRange = "7d";
  // Which time-series lines are visible.
  const series = { calls: true, successful: true, goal_completed: false, transfers: false, failed: false };
  const SERIES_META = {
    calls: ["Calls", "#4f46e5"], successful: ["Successful", "#006a61"],
    goal_completed: ["Goal completed", "#3130c0"], transfers: ["Human transfers", "#f59e0b"],
    failed: ["Failed", "#ba1a1a"],
  };
  const OUTCOME_COLOR = {
    "Completed": "text-secondary", "Human Transfer": "text-[#b45309]",
    "Partial": "text-[#b45309]", "Failed": "text-error", "Abandoned": "text-on-surface-variant",
    "In Progress": "text-on-surface-variant",
  };
  const OUTCOME_ICON = {
    "Completed": ["✓", "text-secondary"], "Human Transfer": ["↗", "text-[#b45309]"],
    "Partial": ["⚠", "text-[#b45309]"], "Failed": ["✕", "text-error"],
    "Abandoned": ["☎", "text-on-surface-variant"], "In Progress": ["•", "text-on-surface-variant"],
  };

  function trend(kpi, unit) {
    if (!kpi || kpi.delta_pct == null) return '<span class="text-xs text-on-surface-variant">-- vs prev</span>';
    const up = kpi.delta_pct > 0;
    const good = kpi.good;
    const cls = good == null ? "text-on-surface-variant" : (good ? "text-secondary" : "text-error");
    const arrow = up ? "arrow_upward" : "arrow_downward";
    return '<span class="text-xs ' + cls + ' inline-flex items-center gap-0.5">' +
      V.icon(arrow, 14) + Math.abs(kpi.delta_pct) + "% vs prev</span>";
  }

  function kpiCard(label, valueHtml, kpi, unit, contextHtml) {
    return '<div class="bg-surface-container-lowest border border-outline-variant/40 rounded-xl p-5">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-3">' + esc(label) + "</div>" +
      '<div class="text-3xl font-bold text-on-surface">' + valueHtml + "</div>" +
      '<div class="mt-2 flex items-center justify-between gap-2">' + trend(kpi, unit) +
      (contextHtml ? '<span class="text-xs text-on-surface-variant">' + contextHtml + "</span>" : "") +
      "</div></div>";
  }

  function pct(v) { return (v == null ? "--" : v + "%"); }

  function costCard(k) {
    const v = k.value;
    const statusText = { below: "below target", warn: "near limit", over: "over target", na: "no data yet" }[k.status];
    const statusCls = { below: "text-secondary", warn: "text-[#b45309]", over: "text-error", na: "text-on-surface-variant" }[k.status];
    const dot = { below: "● ", warn: "~ ", over: "⚠ ", na: "" }[k.status];
    const value = v == null ? "--" : "₹" + v.toFixed(2);
    return '<div class="bg-surface-container-lowest border border-outline-variant/40 rounded-xl p-5">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-3">Avg Cost / Minute</div>' +
      '<div class="text-3xl font-bold text-on-surface">' + value + (v == null ? "" : '<span class="text-lg text-on-surface-variant"> / min</span>') + "</div>" +
      '<div class="mt-2 text-xs ' + statusCls + '">' + dot + "Target ₹" + k.target.toFixed(2) + " " + statusText + "</div>" +
      "</div>";
  }

  function chart(buckets) {
    const W = 900, H = 240, pad = 28;
    if (!buckets.length) return '<div class="text-sm text-on-surface-variant py-10 text-center">No call data in this period.</div>';
    const visible = Object.keys(series).filter((k) => series[k]);
    let max = 1;
    buckets.forEach((b) => visible.forEach((k) => { if (b[k] > max) max = b[k]; }));
    const n = buckets.length;
    const x = (i) => pad + (n === 1 ? (W - 2 * pad) / 2 : (i * (W - 2 * pad)) / (n - 1));
    const y = (val) => H - pad - (val / max) * (H - 2 * pad);

    let svg = '<svg viewBox="0 0 ' + W + " " + H + '" class="w-full" style="height:180px">';
    // horizontal gridlines
    for (let g = 0; g <= 4; g++) {
      const gy = pad + (g * (H - 2 * pad)) / 4;
      svg += '<line x1="' + pad + '" y1="' + gy + '" x2="' + (W - pad) + '" y2="' + gy + '" stroke="#e5eeff" stroke-width="1"/>';
    }
    visible.forEach((k) => {
      const color = SERIES_META[k][1];
      const pts = buckets.map((b, i) => x(i) + "," + y(b[k])).join(" ");
      svg += '<polyline points="' + pts + '" fill="none" stroke="' + color + '" stroke-width="2.5" stroke-linejoin="round"/>';
      buckets.forEach((b, i) => { svg += '<circle cx="' + x(i) + '" cy="' + y(b[k]) + '" r="2.5" fill="' + color + '"/>'; });
    });
    // sparse x labels
    const step = Math.ceil(n / 8);
    buckets.forEach((b, i) => {
      if (i % step === 0 || i === n - 1)
        svg += '<text x="' + x(i) + '" y="' + (H - 6) + '" font-size="10" fill="#777587" text-anchor="middle">' + esc(b.label) + "</text>";
    });
    svg += "</svg>";
    return svg;
  }

  function chartLegend() {
    return Object.keys(SERIES_META).map((k) => {
      const [label, color] = SERIES_META[k];
      const on = series[k];
      return '<button data-series="' + k + '" class="chart-toggle inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border ' +
        (on ? "border-outline-variant" : "border-outline-variant/40 opacity-40") + '">' +
        '<span style="width:10px;height:10px;border-radius:9999px;background:' + color + '"></span>' + esc(label) + "</button>";
    }).join(" ");
  }

  function outcomeBadge(o) {
    return '<span class="' + (OUTCOME_COLOR[o] || "text-on-surface-variant") + ' font-medium">' + esc(o) + "</span>";
  }

  function healthBar(h) {
    const color = h >= 80 ? "#006a61" : (h >= 70 ? "#b45309" : "#ba1a1a");
    return '<div class="flex items-center gap-2"><div style="width:70px;height:6px;border-radius:9999px;background:#e5eeff">' +
      '<div style="width:' + h + '%;height:6px;border-radius:9999px;background:' + color + '"></div></div>' +
      '<span class="text-xs">' + h + "</span></div>";
  }

  function rangeSelector() {
    const opts = [["today", "Today"], ["7d", "7 days"], ["30d", "30 days"]];
    return '<div class="inline-flex rounded-lg border border-outline-variant/60 overflow-hidden">' +
      opts.map(([k, label]) =>
        '<button data-range="' + k + '" class="range-btn px-3 py-1.5 text-sm ' +
        (k === curRange ? "bg-primary-container text-on-primary" : "hover:bg-surface-container") + '">' + label + "</button>"
      ).join("") + "</div>";
  }

  views.overview = async function () {
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Overview</h1>' +
      '<p class="text-on-surface-variant mt-1">Monitor your AI agents, business outcomes, and call performance.</p></div>' +
      rangeSelector() + "</div>";
    app().innerHTML = layout("overview", header + '<div id="ov" class="text-on-surface-variant">Loading…</div>');
    bindRange();

    let d;
    try { d = await api("/v1/analytics/business?range=" + curRange); }
    catch (e) { document.getElementById("ov").textContent = e.message; return; }

    const k = d.kpis;
    // Empty workspace: no calls yet → friendly guidance, never misleading zeros.
    if (k.calls_handled.value === 0) {
      document.getElementById("ov").innerHTML = emptyOverview(d);
      bind("ov_create", "click", () => { location.hash = "#/agents"; });
      return;
    }

    const successCtx = d.success_rate != null ? d.success_rate + "% of calls" : "";
    const kpis =
      '<div class="grid grid-cols-2 md:grid-cols-3 gap-4 mb-6">' +
      kpiCard("Calls Handled", k.calls_handled.value, k.calls_handled, null, "this period") +
      kpiCard("Goal Completion", pct(k.goal_completion_rate.value), k.goal_completion_rate, null, "business goals met") +
      kpiCard("AI Containment", pct(k.containment_rate.value), k.containment_rate, null, "no human needed") +
      kpiCard("Successful Calls", k.successful_calls.value, k.successful_calls, null, successCtx) +
      costCard(k.avg_cost_per_minute) +
      kpiCard("Cost / Successful", k.cost_per_successful_outcome.value == null ? "--" : "₹" + k.cost_per_successful_outcome.value,
              k.cost_per_successful_outcome, null, "per outcome") +
      "</div>";

    const perf =
      '<div class="' + C.card + ' mb-6"><div class="flex items-center justify-between mb-4">' +
      '<div class="font-medium">Call Performance</div>' +
      '<div class="flex flex-wrap gap-1.5" id="legend">' + chartLegend() + "</div></div>" +
      '<div id="chart">' + chart(d.timeseries.buckets) + "</div></div>";

    document.getElementById("ov").innerHTML =
      kpis + perf +
      '<div class="grid lg:grid-cols-2 gap-6 mb-6">' + agentSection(d.agents) + goalSection(d.goals) + "</div>" +
      alertsSection(d.alerts) +
      '<div class="grid lg:grid-cols-3 gap-6 mb-6"><div class="lg:col-span-1">' + costSection(d.cost) + "</div>" +
      '<div class="lg:col-span-2">' + recentSection(d.recent_calls) + "</div></div>";

    bindLegend(d.timeseries.buckets);
    bindAlertActions();
  };

  function emptyOverview(d) {
    const hasAgents = (d.agents && d.agents.length) > 0;
    const msg = hasAgents
      ? ["Your agents are ready", "Start your first call and performance will appear here."]
      : ["No calls yet", "Deploy an agent and your call activity will appear here."];
    return '<div class="' + C.card + ' text-center py-16 max-w-lg mx-auto">' +
      '<div class="text-primary-container mb-3">' + V.icon("call", 44) + "</div>" +
      '<div class="text-lg font-medium">' + msg[0] + "</div>" +
      '<p class="text-sm text-on-surface-variant mt-1 mb-5">' + msg[1] + "</p>" +
      '<button id="ov_create" class="' + C.btn + ' mx-auto">' + V.icon(hasAgents ? "smart_toy" : "add", 18) +
      (hasAgents ? "View agents" : "Create Agent") + "</button></div>";
  }


  function agentStatusLabel(a) {
    if (a.needs_attention) return '<span class="text-[#b45309]">⚠ Attention</span>';
    if (!a.calls) return '<span class="text-on-surface-variant">○ Idle</span>';
    return '<span class="text-secondary">● Healthy</span>';
  }

  function agentSection(agents) {
    const shown = (agents || []).slice(0, 5);
    const rows = shown.map((a) =>
      "<tr" + (a.needs_attention ? " class='bg-error/5'" : "") + ">" +
      "<td class='" + C.td + "'><a class='text-primary-container hover:underline' href='#/agents/" + esc(a.agent_id) + "'>" + esc(a.name) + "</a></td>" +
      "<td class='" + C.td + "'>" + agentStatusLabel(a) + "</td>" +
      "<td class='" + C.td + "'>" + a.calls + "</td>" +
      "<td class='" + C.td + "'>" + (a.calls ? a.goal_completion + "%" : "--") + "</td>" +
      "<td class='" + C.td + "'>" + (a.calls ? a.containment + "%" : "--") + "</td>" +
      "<td class='" + C.td + "'>" + (a.cost_per_min == null ? "--" : "\u20b9" + a.cost_per_min) + "</td>" +
      "<td class='" + C.td + "'>" + (a.calls ? (function(h){var c=h>=80?"#006a61":h>=70?"#b45309":"#ba1a1a";return '<span style="display:inline-flex;align-items:center;gap:6px"><span style="width:8px;height:8px;border-radius:9999px;background:'+c+'"></span><span class="text-sm font-medium">'+h+"</span></span>";})(a.health) : "--") + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='7'>No agents yet.</td></tr>";
    return '<div class="' + C.card + ' h-full"><div class="flex items-center justify-between mb-3">' +
      '<div class="font-medium">Agent Health</div>' +
      '<a href="#/agents" class="text-sm text-primary-container hover:underline">View all agents</a></div>' +
      '<div class="overflow-x-auto"><table class="w-full">' +
      "<thead><tr>" + ["Agent", "Status", "Calls", "Goal", "Contain", "Cost/min", "Health"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div></div>";
  }

  function goalSection(goals) {
    const rows = (goals || []).map((g) => {
      const color = g.completion_rate >= 80 ? "#006a61" : (g.completion_rate >= 50 ? "#b45309" : "#ba1a1a");
      return '<div class="mb-3"><div class="flex justify-between text-sm mb-1"><span>' + esc(g.name) + "</span>" +
        '<span class="text-on-surface-variant">' + g.completion_rate + "% \u00b7 " + g.completed + "/" + g.total + "</span></div>" +
        '<div style="height:6px;border-radius:9999px;background:#e5eeff"><div style="width:' + g.completion_rate +
        '%;height:6px;border-radius:9999px;background:' + color + '"></div></div></div>';
    }).join("") ||
      '<div class="text-center py-6"><div class="text-sm font-medium">No goals configured</div>' +
      '<p class="text-sm text-on-surface-variant mt-1">Add business goals to measure what your agents accomplish.</p></div>';
    return '<div class="' + C.card + ' h-full"><div class="font-medium mb-3">Business Goals</div>' + rows + "</div>";
  }

  function alertsSection(alerts) {
    if (!alerts || !alerts.length) return "";
    const items = alerts.map((a) => {
      const sev = a.severity === "high";
      return '<div class="flex items-start justify-between gap-4 py-3 border-b border-outline-variant/20 last:border-0">' +
        '<div class="flex items-start gap-3"><span class="' + (sev ? "text-error" : "text-[#b45309]") + ' mt-0.5">' + V.icon("warning", 18) + "</span>" +
        '<div><div class="text-sm font-medium">' + esc(a.title) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(a.detail) + "</div></div></div>" +
        '<a href="' + esc(a.action.href) + '" class="inline-flex items-center gap-1 border border-outline-variant/60 px-2.5 py-1 rounded-lg text-xs hover:bg-surface-container shrink-0">' + esc(a.action.label) + "</a></div>";
    }).join("");
    return '<div class="' + C.card + ' mb-6 p-5"><div class="flex items-center gap-2 font-medium mb-2">' +
      V.icon("warning_amber", 18) + " Needs Attention</div>" + items + "</div>";
  }

  function costSection(cost) {
    const cpm = cost.avg_cost_per_minute;
    const sc = { below: "text-secondary", warn: "text-[#b45309]", over: "text-error", na: "text-on-surface-variant" }[cost.status];
    const label = cost.status === "over" ? "Above target" : (cost.status === "warn" ? "Near limit" : (cost.status === "na" ? "No data" : "On target"));
    const barPct = cpm == null ? 0 : Math.min(100, Math.round((cpm / cost.hard_limit) * 100));
    const barColor = cost.status === "over" ? "#ba1a1a" : (cost.status === "warn" ? "#b45309" : "#006a61");
    const row = (lbl, val) =>
      '<div class="flex justify-between items-center py-2 border-b border-outline-variant/20 last:border-0">' +
      '<span class="text-sm text-on-surface-variant">' + lbl + "</span>" +
      '<span class="text-sm font-medium">' + val + "</span></div>";
    return '<div class="' + C.card + ' p-5 h-full"><div class="font-medium mb-4">Cost & Efficiency</div>' +
      row("Total cost", cost.total_inr != null ? "INR " + cost.total_inr : "--") +
      row("Average / min", cpm == null ? "--" : "INR " + cpm) +
      row("Target / min", "INR " + cost.target.toFixed(2)) +
      row("Cost / successful", cost.cost_per_successful_outcome == null ? "--" : "INR " + cost.cost_per_successful_outcome) +
      '<div class="mt-4 pt-3 border-t border-outline-variant/20">' +
      '<div class="flex justify-between text-xs text-on-surface-variant mb-1.5">' +
      '<span>' + (cpm == null ? "--" : "INR " + cpm) + " / min</span>" +
      '<span class="' + sc + '">' + label + "</span></div>" +
      '<div style="height:6px;border-radius:9999px;background:#e5eeff"><div style="width:' + barPct + '%;height:6px;border-radius:9999px;background:' + barColor + '"></div></div>' +
      '<div class="text-xs text-on-surface-variant mt-1">Budget: INR ' + cost.target.toFixed(2) + " / min target</div></div></div>";
  }

  function recentSection(calls) {
    const rows = (calls || []).slice(0, 8).map((c) =>
      "<tr><td class='" + C.td + "'>" + esc(c.caller) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.agent) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.goal) + "</td>" +
      "<td class='" + C.td + "'><span class='" + (OUTCOME_COLOR[c.outcome] || "") + "'>" + (OUTCOME_ICON[c.outcome] || "") + " " + esc(c.outcome) + "</span></td>" +
      "<td class='" + C.td + "'>" + fmtDur(c.duration_ms) + "</td>" +
      "<td class='" + C.td + "'>" + (c.cost == null ? "--" : "₹" + c.cost) + "</td>" +
      "<td class='" + C.td + "'>" + fmtDate(c.time) + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='7'>No calls yet.</td></tr>";
    return '<div class="' + C.card + ' h-full"><div class="flex items-center justify-between mb-3">' +
      '<div class="font-medium">Recent Calls</div>' +
      '<a href="#/calls" class="text-sm text-primary-container hover:underline">View all calls</a></div>' +
      '<div class="overflow-x-auto"><table class="w-full">' +
      "<thead><tr>" + ["Caller", "Agent", "Goal", "Outcome", "Duration", "Cost", "Time"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div></div>";
  }

  function bindRange() {
    document.querySelectorAll(".range-btn").forEach((b) => b.addEventListener("click", () => {
      curRange = b.dataset.range; views.overview();
    }));
  }
  function bindLegend(buckets) {
    document.querySelectorAll(".chart-toggle").forEach((b) => b.addEventListener("click", () => {
      const k = b.dataset.series; series[k] = !series[k];
      document.getElementById("chart").innerHTML = chart(buckets);
      document.getElementById("legend").innerHTML = chartLegend();
      bindLegend(buckets);
    }));
  }
  function bindAlertActions() { /* links use hrefs; nothing extra needed */ }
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
    "Partial": ["⚠", "text-[#b45309]"], "Failed": ["✕", "text-error"],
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
  const GOAL_TEMPLATES = [
    ["book_appointment", "Book appointment", ["Name", "Date", "Preferred time"], "Appointment is confirmed"],
    ["answer_questions", "Answer customer questions", ["Question"], "Question answered from knowledge"],
    ["qualify_lead", "Qualify lead", ["Name", "Budget", "Timeline"], "Lead marked qualified"],
    ["create_ticket", "Create support ticket", ["Issue", "Contact"], "Ticket created"],
    ["transfer_human", "Transfer to human", [], "Call transferred to an agent"],
    ["collect_info", "Collect customer information", ["Name", "Phone"], "Details captured"],
  ];

  const money = (v) => (v == null ? "--" : "₹" + v);
  const rate = (v, calls) => (calls ? v + "%" : "--");
  function statusBadge(s) {
    const x = STATUS[s] || STATUS.draft;
    return '<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ' +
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
      '<button id="tpl" class="' + C.ghost + '">' + icon("dashboard_customize", 18) + "Create from Template</button>" +
      '<button id="new" class="' + C.btn + '">' + icon("add", 18) + "New Agent</button></div></div>";
    app().innerHTML = layout("agents", header + '<div id="ag" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", newAgentModal);
    bind("tpl", "click", newAgentModal);

    let data;
    try { data = await api("/v1/analytics/agents?range=30d"); }
    catch (e) { document.getElementById("ag").textContent = e.message; return; }
    _cache = data.agents || [];

    const s = data.summary;
    const tile = (big, label, dot) =>
      '<div class="border border-outline-variant/50 rounded-xl px-4 py-2.5 flex items-center gap-2.5 bg-surface-container-lowest">' +
      (dot ? dot : "") +
      '<span class="text-lg font-semibold">' + big + "</span>" +
      '<span class="text-sm text-on-surface-variant">' + esc(label) + "</span></div>";
    const dotSpan = (color) => '<span style="width:8px;height:8px;border-radius:9999px;background:' + color + '"></span>';
    const summaryLine =
      '<div class="flex flex-wrap gap-3 mb-6">' +
      tile(s.total, "Total agents") +
      tile(s.active, "Active", dotSpan("#006a61")) +
      tile(s.draft + s.ready, "Draft / Ready", dotSpan("#c7c4d8")) +
      tile(s.needs_attention, "Needs attention", '<span class="text-[#b45309] text-sm">⚠</span>') +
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
      return '<button type="button" id="' + id + '" class="vo-dd-trigger inline-flex items-center gap-1.5 border border-outline-variant/50 bg-surface-container-lowest px-3 py-1.5 rounded-lg text-sm hover:bg-surface-container transition-colors">' +
        '<span id="' + id + '_lbl">' + esc(label) + '</span>' + icon("expand_more", 16) + '</button>';
    }
    function ddPanel(id, items) {
      return '<div class="vo-dd-panel" id="' + id + '_panel">' +
        items.map(([val, label, cls]) =>
          '<button type="button" data-val="' + esc(val) + '" class="vo-dd-item dd-item">' +
          (cls ? '<span style="width:8px;height:8px;border-radius:9999px;background:currentColor;opacity:.6;flex-shrink:0"></span>' : '<span style="width:8px"></span>') +
          esc(label) + '</button>').join("") + '</div>';
    }

    const controls =
      '<div class="flex flex-wrap items-center gap-2 mb-4">' +
      '<div class="relative flex-1 min-w-[180px] max-w-xs">' +
      '<span class="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant pointer-events-none">' + icon("search", 16) + "</span>" +
      '<input id="q" class="' + C.input + ' pl-8" placeholder="Search agents..."/></div>' +
      '<div class="vo-dd">' + ddBtn("dd_status", "All statuses") + ddPanel("dd_status_panel", DD_STATUS) + "</div>" +
      '<div class="vo-dd">' + ddBtn("dd_sort", "Sort: Health") + ddPanel("dd_sort_panel", DD_SORT.map(([v, l]) => [v, l, null])) + "</div>" +
      '<div class="ml-auto inline-flex rounded-lg border border-outline-variant/60 overflow-hidden">' +
      '<button id="vcards" class="view-btn px-3 py-1.5 text-sm bg-primary-container text-on-primary">Cards</button>' +
      '<button id="vtable" class="view-btn px-3 py-1.5 text-sm hover:bg-surface-container">Table</button></div></div>';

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
    document.getElementById("vcards").className = "view-btn px-3 py-1.5 text-sm " + (view === "cards" ? "bg-primary-container text-on-primary" : "hover:bg-surface-container");
    document.getElementById("vtable").className = "view-btn px-3 py-1.5 text-sm " + (view === "table" ? "bg-primary-container text-on-primary" : "hover:bg-surface-container");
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
        (filtered ? "" : '<button id="empty_new" class="' + C.btn + ' mx-auto">' + icon("add", 18) + "Create Agent</button>") + "</div>";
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
  const outBtn = "inline-flex items-center gap-1 border border-outline-variant/60 px-3 py-1.5 rounded-lg text-sm hover:bg-surface-container transition-colors";

  function stat(v, label) {
    return '<div><div class="text-lg font-semibold">' + esc(v) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(label) + "</div></div>";
  }

  function kebab(a) {
    const extra = a.raw_status === "active"
      ? '<button data-act="pause" data-id="' + a.agent_id + '" class="kmenu-act block w-full text-left px-3 py-1.5 hover:bg-surface-container">Pause</button>'
      : (a.raw_status === "paused"
        ? '<button data-act="resume" data-id="' + a.agent_id + '" class="kmenu-act block w-full text-left px-3 py-1.5 hover:bg-surface-container">Resume</button>' : "");
    return '<div class="relative">' +
      '<button class="kebab p-1 rounded hover:bg-surface-container text-on-surface-variant">' + icon("more_vert", 18) + "</button>" +
      '<div class="kmenu hidden absolute right-0 mt-1 w-40 bg-surface-container-lowest border border-outline-variant/50 rounded-lg shadow-lg z-20 py-1 text-sm">' +
      '<a href="' + _open(a.agent_id) + '" class="block px-3 py-1.5 hover:bg-surface-container">Open agent</a>' +
      '<a href="' + _open(a.agent_id) + '/configure" class="block px-3 py-1.5 hover:bg-surface-container">Edit</a>' +
      extra + "</div></div>";
  }

  function infoPanel(kind, title, body) {
    const style = kind === "amber" ? "bg-[#b45309]/8 border border-[#b45309]/20"
      : "bg-surface-container border border-outline-variant/40";
    const ic = kind === "amber"
      ? '<span class="text-[#b45309] shrink-0">' + icon("warning", 18) + "</span>"
      : '<span class="text-primary-container shrink-0">' + icon("checklist", 18) + "</span>";
    return '<div class="rounded-lg ' + style + ' px-3 py-3 flex items-start gap-2">' + ic +
      '<div><div class="text-sm font-medium">' + esc(title) + "</div>" +
      (body ? '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(body) + "</div>" : "") + "</div></div>";
  }

  function healthText(score) {
    const color = score >= 80 ? "#006a61" : (score >= 70 ? "#b45309" : "#ba1a1a");
    return '<span class="inline-flex items-center gap-1.5 text-sm">'
      + '<span style="width:8px;height:8px;border-radius:9999px;background:' + color + '"></span>'
      + '<span class="font-medium text-on-surface">' + score + "</span></span>";
  }

  function card(a) {
    const id = a.agent_id;
    const head =
      '<div class="flex items-start justify-between gap-2 mb-4">' +
      '<div class="min-w-0"><a href="' + _open(id) + '" class="font-medium text-base hover:text-primary-container">' + esc(a.name) + "</a>" +
      '<p class="text-sm text-on-surface-variant mt-0.5 line-clamp-2">' + esc(a.description || "No description yet") + "</p></div>" +
      '<div class="flex items-center gap-1 shrink-0">' + statusBadge(a.status) + kebab(a) + "</div></div>";

    let body;
    if (a.status === "draft") {
      body = infoPanel("blue", "Setup incomplete", a.readiness.completed + " of " + a.readiness.total + " steps completed") +
        '<a href="' + _open(id) + '" class="' + C.btn + ' w-full justify-center" style="margin-top:auto">Continue setup</a>';
    } else if (a.status === "ready") {
      body = infoPanel("blue", "Ready to deploy", "All setup steps complete") +
        '<a href="' + _open(id) + '" class="' + C.btn + ' w-full justify-center" style="margin-top:auto">Deploy</a>';
    } else if (a.calls === 0) {
      body = infoPanel(a.status === "needs_attention" ? "amber" : "blue", "No calls yet",
        "Your activity will appear here once it handles its first call.") +
        '<div class="flex justify-end" style="margin-top:auto;padding-top:1rem"><a href="' + _open(id) + '" class="' + outBtn + '">Open Agent →</a></div>';
    } else {
      const metrics =
        '<div class="grid grid-cols-4 gap-2 mb-1">' +
        stat(a.calls, "Calls") + stat(rate(a.goal_success_rate, a.calls), "Goal success") +
        stat(rate(a.containment_rate, a.calls), "AI containment") + stat(money(a.cost_per_minute), "Cost/min") +
        "</div>";
      const lang = a.languages && a.languages.length
        ? '<span class="inline-flex items-center gap-1">' + icon("language", 14) + esc(a.languages.join(" · ")) + "</span>" : "<span></span>";
      const phone = a.phone_number
        ? '<span class="inline-flex items-center gap-1">' + icon("call", 14) + esc(a.phone_number) + "</span>" : "";
      const langRow = (a.languages && a.languages.length) || a.phone_number
        ? '<div class="flex items-center justify-between text-xs text-on-surface-variant py-3 my-3 border-t border-b border-outline-variant/30">' + lang + phone + "</div>"
        : '<div class="my-3"></div>';
      const reason = a.status === "needs_attention" && a.attention_reason
        ? '<div class="text-sm text-[#b45309] mb-3">⚠ ' + esc(a.attention_reason) + "</div>" : "";
      body = metrics + langRow + reason +
        '<div class="flex items-center justify-between" style="margin-top:auto">' + healthText(a.health_score) +
        '<a href="' + _open(id) + '" class="' + outBtn + '">Open Agent →</a></div>';
    }
    return '<div class="' + C.card + ' flex flex-col h-full">' + head + body + "</div>";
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
      ? '<span class="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant">' +
        icon("language", 14) + esc(d.languages.join(" · ")) + "</span>" : "";
    const phoneBadge = d.phone_number
      ? '<span class="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant">' +
        icon("call", 14) + esc(d.phone_number) + "</span>" : "";

    const tabsBar = '<div class="flex gap-0 border-b border-outline-variant/40 mt-6 mb-0 overflow-x-auto">' +
      TABS.map((t) => '<a href="#/agents/' + esc(id) + "/" + t +
        '" class="px-4 py-2.5 text-sm capitalize whitespace-nowrap transition-colors ' +
        (t === tab ? "border-b-2 border-primary-container text-primary-container font-medium"
                   : "text-on-surface-variant hover:text-on-surface border-b-2 border-transparent") + '">' +
        t.charAt(0).toUpperCase() + t.slice(1) + "</a>").join("") + "</div>";

    document.getElementById("d").innerHTML =
      '<div class="flex items-start justify-between gap-4 p-6 bg-surface-container-lowest rounded-xl border border-outline-variant/40">' +
      '<div><div class="flex items-center gap-3 mb-1"><h1 class="text-xl font-semibold">' + esc(d.name) + "</h1>" +
      statusBadge(d.status) + "</div>" +
      '<div class="text-sm text-on-surface-variant mb-2">' + esc(d.description || "No description yet") + "</div>" +
      '<div class="flex flex-wrap items-center gap-2">' + langBadge + phoneBadge + "</div></div>" +
      '<div class="flex gap-2 shrink-0">' + actions + "</div></div>" +
      tabsBar +
      '<div id="tabc" class="pt-6"></div>';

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
    if (tab === "knowledge") return renderLinkTab(c, "Knowledge", "menu_book", "Connect documents and FAQs so this agent can answer from approved sources.", "#/knowledge");
    if (tab === "tools") return renderLinkTab(c, "Tools", "build", "Give this agent actions: calendar, call transfer, webhooks and more.", "#/tools");
    if (tab === "calls") return renderCallsTab(d, c);
    if (tab === "analytics") return renderAnalyticsTab(d, c);
  }

  // ---- Readiness ------------------------------------------------------------
  function readinessPanel(d) {
    const r = d.readiness;
    const done = r.completed >= r.total;
    const items = r.items.map((i) =>
      '<div class="flex items-center gap-2"><span class="' + (i.done ? "text-secondary" : "text-[#b45309]") + '">' +
      icon(i.done ? "check_circle" : "radio_button_unchecked", 18) + "</span>" +
      '<span class="text-sm ' + (i.done ? "" : "text-on-surface-variant") + '">' + esc(i.label) + "</span></div>").join("");
    return '<div class="' + C.card + ' mb-6 p-5">' +
      '<div class="flex items-center justify-between mb-4">' +
      '<div class="font-medium">Setup checklist</div>' +
      '<div class="text-sm ' + (done ? "text-secondary" : "text-on-surface-variant") + ' flex items-center gap-1">' +
      (done ? icon("check_circle", 16) : "") + r.completed + "/" + r.total + " complete</div></div>" +
      '<div class="grid md:grid-cols-2 gap-3 mb-5">' + items + "</div>" +
      '<div class="pt-4 border-t border-outline-variant/30">' +
      (r.ready ? '<button id="rp_deploy" class="' + C.btn + '">' + icon("rocket_launch", 16) + "Deploy agent</button>"
        : '<p class="text-sm text-on-surface-variant">Complete all steps above, then deploy.</p>') + "</div></div>";
  }

  // ---- Performance strip ----------------------------------------------------
  function perfGrid(p, calls) {
    const kpi = (label, val) =>
      '<div class="' + C.card + ' p-4"><div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-1">' + label +
      '</div><div class="text-2xl font-semibold">' + val + "</div></div>";
    const na = calls === 0;
    return '<div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">' +
      kpi("Calls", p.calls) +
      kpi("Goal completion", na ? "--" : p.goal_completion_rate + "%") +
      kpi("AI containment", na ? "--" : p.containment_rate + "%") +
      kpi("Successful", p.successful_calls) +
      kpi("Avg duration", na ? "--" : fmtDur(p.average_duration_ms)) +
      kpi("Cost / min", na ? "--" : money(p.cost_per_minute)) +
      kpi("Cost / outcome", p.cost_per_successful_outcome == null ? "--" : "₹" + p.cost_per_successful_outcome) +
      '<div class="' + C.card + ' p-4"><div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-1">Health</div>' +
      (na ? '<div class="text-2xl font-semibold">--</div>' : healthText(p.health_score)) + "</div>" +
      "</div>";
  }

  // ---- Issues ---------------------------------------------------------------
  function issuesPanel(issues) {
    if (!issues || !issues.length) return "";
    const items = issues.map((a) => {
      const sev = a.severity === "high";
      return '<div class="flex items-start justify-between gap-4 py-3 border-b border-outline-variant/20 last:border-0">' +
        '<div class="flex items-start gap-3"><span class="' + (sev ? "text-error" : "text-[#b45309]") + ' mt-0.5">' + icon("warning", 18) + "</span>" +
        '<div><div class="text-sm font-medium">' + esc(a.title) + "</div>" +
        '<div class="text-xs text-on-surface-variant mt-0.5">' + esc(a.detail) + "</div></div></div>" +
        '<a href="' + esc(a.action.href) + '" class="' + outBtn + ' shrink-0 text-xs">' + esc(a.action.label) + "</a></div>";
    }).join("");
    return '<div class="' + C.card + ' mb-6 p-5"><div class="flex items-center gap-2 font-medium mb-2">' +
      icon("warning_amber", 18) + "Needs Attention</div>" + items + "</div>";
  }

  // ---- Goals ----------------------------------------------------------------
  function goalPerfList(goals) {
    if (!goals || !goals.length) {
      return '<div class="text-center py-8"><div class="text-on-surface-variant text-sm">No goal outcomes yet</div>' +
        '<p class="text-xs text-on-surface-variant mt-1">Goal results will appear once calls are handled.</p></div>';
    }
    return goals.map((g) => {
      const pct = g.completion_rate;
      const color = pct >= 80 ? "#006a61" : (pct >= 50 ? "#b45309" : "#ba1a1a");
      const label = pct >= 80 ? "text-secondary" : (pct >= 50 ? "text-[#b45309]" : "text-error");
      return '<div class="py-3 border-b border-outline-variant/20 last:border-0">' +
        '<div class="flex items-center justify-between mb-2"><span class="text-sm font-medium">' + esc(g.name) + "</span>" +
        '<span class="text-sm font-semibold ' + label + '">' + pct + "%</span></div>" +
        '<div class="flex items-center gap-3">' +
        '<div class="flex-1" style="height:6px;border-radius:9999px;background:#e5eeff"><div style="width:' + pct +
        '%;height:6px;border-radius:9999px;background:' + color + '"></div></div>' +
        '<span class="text-xs text-on-surface-variant">' + g.completed + "/" + g.total + "</span></div></div>";
    }).join("");
  }

  // ---- Recent calls ---------------------------------------------------------
  function recentCallsTable(calls) {
    if (!calls || !calls.length) {
      return '<div class="text-center py-8 text-sm text-on-surface-variant">No calls yet</div>';
    }
    const rows = calls.map((c) => {
      const [ic, cls] = OUTCOME_ICON[c.outcome] || ["•", ""];
      return '<tr class="border-b border-outline-variant/20 hover:bg-surface-container/30 transition-colors last:border-0">' +
        '<td class="py-3 pr-4 text-sm">' + esc(c.caller) + "</td>" +
        '<td class="py-3 pr-4 text-sm text-on-surface-variant">' + esc(c.goal) + "</td>" +
        '<td class="py-3 pr-4 text-sm"><span class="' + cls + '">' + ic + " " + esc(c.outcome) + "</span></td>" +
        '<td class="py-3 pr-4 text-sm">' + fmtDur(c.duration_ms) + "</td>" +
        '<td class="py-3 pr-4 text-sm">' + (c.cost == null ? "--" : "₹" + c.cost) + "</td>" +
        '<td class="py-3 text-xs text-on-surface-variant">' + fmtDate(c.time) + "</td></tr>";
    }).join("");
    const th = (t) => '<th class="pb-2 pr-4 text-xs font-medium uppercase tracking-wide text-on-surface-variant text-left">' + t + "</th>";
    return '<div class="overflow-x-auto"><table class="w-full">' +
      '<thead><tr>' + ["Caller","Goal","Outcome","Duration","Cost","Time"].map(th).join("") + "</tr></thead>" +
      "<tbody>" + rows + "</tbody></table></div>";
  }

  // ---- Overview tab ---------------------------------------------------------
  function renderOverviewTab(d, c) {
    const parts = [];
    if (d.status === "draft" || d.status === "ready") { parts.push(readinessPanel(d)); }
    else {
      if (d.status === "needs_attention") parts.push(issuesPanel(d.issues));
      parts.push(perfGrid(d.performance, d.performance.calls));
      if (d.status !== "needs_attention") parts.push(issuesPanel(d.issues));
    }
    const goalsCard = '<div class="' + C.card + ' p-5 h-full">' +
      '<div class="font-medium mb-1">Business Goals</div>' +
      '<div class="text-xs text-on-surface-variant mb-4">' + (d.goals_count || 0) + " configured</div>" +
      goalPerfList(d.goals) + "</div>";
    const recentCard = '<div class="' + C.card + ' p-5 h-full">' +
      '<div class="font-medium mb-1">Recent Calls</div>' +
      '<div class="text-xs text-on-surface-variant mb-4">' + (d.performance ? d.performance.calls : 0) + " total</div>" +
      recentCallsTable((d.recent_calls || []).slice(0, 6)) + "</div>";
    parts.push('<div class="grid lg:grid-cols-2 gap-6">' + goalsCard + recentCard + "</div>");
    c.innerHTML = parts.join("");
    bind("rp_deploy", "click", () => deployPanel(d));
  }

  function renderConfigureTab(d, c) {
    const row = (ic, label, content) =>
      '<div class="py-5 border-b border-outline-variant/30 last:border-0">' +
      '<div class="flex items-start gap-3 mb-3"><span class="text-primary-container mt-0.5">' + icon(ic, 18) + "</span>" +
      '<div class="font-medium text-sm">' + esc(label) + "</div></div>" + content + "</div>";

    const identityRow = row("badge", "Agent Identity",
      '<div class="grid md:grid-cols-2 gap-4">' +
      '<div><label class="' + C.label + '">Agent name</label>' +
      '<input id="cf_name" class="' + C.input + '" value="' + esc(d.name) + '"/></div>' +
      '<div><label class="' + C.label + '">Role description</label>' +
      '<input class="' + C.input + ' opacity-60" value="' + esc(d.description || "Not set") + '" disabled/></div>' +
      "</div>");

    const purposeRow = row("description", "Purpose and Instructions",
      '<label class="' + C.label + '">What should this agent do?</label>' +
      '<textarea id="cf_desc" rows="5" class="' + C.input + '" placeholder="Handle incoming calls, answer FAQs and book appointments.">' +
      esc(d.description || "") + "</textarea>" +
      '<p class="text-xs text-on-surface-variant mt-2">Write in plain language. The agent will follow these instructions on every call.</p>');

    const langText = (d.languages && d.languages.length ? d.languages.join(" - ") : "No calls yet. Language is auto-detected.");
    const langRow = row("language", "Languages",
      '<div class="flex items-center gap-3 p-3 rounded-lg bg-surface-container border border-outline-variant/40">' +
      icon("language", 18) +
      '<div><div class="text-sm font-medium">' + esc(langText) + "</div>" +
      '<div class="text-xs text-on-surface-variant mt-0.5">Detected from call activity. Voice mapping is in advanced settings.</div></div></div>');

    c.innerHTML = '<div class="max-w-2xl"><div class="' + C.card + ' p-6">' +
      identityRow + purposeRow + langRow +
      '<div class="pt-5 flex items-center gap-3">' +
      '<button id="cf_save" class="' + C.btn + '">Save changes</button>' +
      '<span id="cf_msg" class="text-sm text-on-surface-variant"></span></div>' +
      "</div></div>";

    bind("cf_save", "click", async () => {
      const msg = document.getElementById("cf_msg");
      msg.textContent = "Saving...";
      try {
        await api("/v1/agents/" + d.agent_id, { method: "PATCH", body: {
          name: document.getElementById("cf_name").value.trim(),
          description: document.getElementById("cf_desc").value.trim() } });
        msg.className = "text-sm text-secondary"; msg.textContent = "Saved";
        setTimeout(() => { if (msg) msg.textContent = ""; }, 2500);
      } catch (e) { msg.className = "text-sm text-error"; msg.textContent = e.message; }
    });
  }

  async function renderGoalsTab(d, c) {
    let goals = [];
    try { goals = await api("/v1/goals?agent_id=" + d.agent_id); } catch (e) {}
    const perfByName = {};
    (d.goals || []).forEach((g) => { perfByName[g.name] = g; });

    // Set of already-added goal names to visually mark templates as added.
    const addedNames = new Set((goals || []).map((g) => g.name));

    // ---- Template picker ---------------------------------------------------
    const templates = GOAL_TEMPLATES.map(([name, label, ask, success], i) => {
      const added = addedNames.has(name);
      return '<button data-i="' + i + '" data-name="' + esc(name) + '" ' +
        (added ? 'disabled aria-pressed="true"' : "") +
        ' class="goal-tpl text-left rounded-xl border transition ' +
        (added
          ? "border-secondary/40 bg-secondary-container/20 opacity-70 cursor-default"
          : "border-outline-variant/40 bg-surface-container-lowest hover:border-primary-container hover:bg-primary-container/5") +
        ' p-4">' +
        '<div class="flex items-start justify-between gap-2">' +
        '<div class="font-medium text-sm">' + esc(label) + "</div>" +
        (added ? '<span class="text-xs text-secondary">Added</span>' : "") + "</div>" +
        (ask.length ? '<div class="text-xs text-on-surface-variant mt-1">Ask for: ' + esc(ask.join(", ")) + "</div>" : "") +
        '<div class="text-xs text-on-surface-variant mt-0.5">Success when: ' + esc(success) + "</div></button>";
    }).join("");

    // ---- Existing goals ----------------------------------------------------
    const existingHtml = (goals || []).length ? (goals || []).map((g) => {
      const p = perfByName[g.name];
      const pct = p ? p.completion_rate : null;
      const pctColor = pct == null ? "#c7c4d8" : (pct >= 80 ? "#006a61" : (pct >= 50 ? "#b45309" : "#ba1a1a"));
      return '<div class="flex items-start justify-between gap-4 py-4 border-b border-outline-variant/20 last:border-0 goal-row" data-id="' + esc(g.id) + '">' +
        '<div class="min-w-0 flex-1">' +
        '<div class="flex items-center gap-2 mb-0.5"><span class="font-medium text-sm">' + esc(g.name.replace(/_/g, " ")) + "</span>" +
        (pct != null ? '<span class="text-xs font-medium" style="color:' + pctColor + '">' + pct + "% success</span>" : "") + "</div>" +
        (g.description ? '<div class="text-xs text-on-surface-variant">' + esc(g.description) + "</div>" : "") +
        (p ? '<div class="text-xs text-on-surface-variant mt-1">' + p.completed + " completed · " + p.failed_or_partial + " failed</div>" : "") +
        "</div>" +
        '<button class="goal-del shrink-0 flex items-center gap-1 border border-outline-variant/50 px-2.5 py-1 rounded-lg text-xs hover:bg-error/10 hover:border-error/40 hover:text-error transition-colors" data-id="' + esc(g.id) + '">' +
        icon("delete", 14) + "Remove</button></div>";
    }).join("") :
    '<div class="text-center py-8"><div class="text-on-surface-variant">' + icon("flag", 28) + "</div>" +
    '<div class="text-sm font-medium mt-2">No goals yet</div>' +
    '<p class="text-xs text-on-surface-variant mt-1">Pick a goal from the templates above to get started.</p></div>';

    // ---- Layout ------------------------------------------------------------
    c.innerHTML =
      '<div class="mb-6"><div class="font-semibold text-base mb-1">What should this agent accomplish?</div>' +
      '<p class="text-sm text-on-surface-variant mb-4">Select business goals. Already added goals are highlighted. Click a goal to add it.</p>' +
      '<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">' + templates + "</div></div>" +
      '<div class="' + C.card + ' p-0 overflow-hidden">' +
      '<div class="px-5 py-4 border-b border-outline-variant/30 flex items-center justify-between">' +
      '<div class="font-medium">This agent\'s goals <span class="text-sm font-normal text-on-surface-variant">' +
      ((goals || []).length ? (goals.length + " configured") : "none") + "</span></div></div>" +
      '<div class="px-5" id="goals-list">' + existingHtml + "</div></div>";

    // Add goal on template click.
    document.querySelectorAll(".goal-tpl:not([disabled])").forEach((b) => b.addEventListener("click", async () => {
      const [name, label, ask, success] = GOAL_TEMPLATES[b.dataset.i];
      const desc = (ask.length ? "Ask for: " + ask.join(", ") + ". " : "") + "Success when: " + success + ".";
      b.disabled = true; b.textContent = "Adding...";
      try { await api("/v1/goals", { method: "POST", body: { agent_id: d.agent_id, name, description: desc } }); renderGoalsTab(d, c); }
      catch (e) { toast(e.message, "error"); b.disabled = false; }
    }));

    // Remove goal.
    document.querySelectorAll(".goal-del").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Remove this goal? Existing call results are kept.")) return;
      try { await api("/v1/goals/" + b.dataset.id, { method: "DELETE" }); renderGoalsTab(d, c); }
      catch (e) { toast(e.message, "error"); }
    }));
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
    modal("🎙 Test " + d.name, "Runs a configuration check against this agent's tools and knowledge.",
      '<div class="text-sm text-on-surface-variant mb-4">Live voice testing needs the telephony layer (go-live). This verifies the wired pieces respond correctly.</div>' +
      '<div id="test_out" class="space-y-2 text-sm"></div>' +
      '<button id="test_run" class="' + C.btn + ' mt-4">Run test</button>');
    bind("test_run", "click", async () => {
      const out = document.getElementById("test_out");
      out.innerHTML = "";
      const line = (ok, txt) => out.insertAdjacentHTML("beforeend",
        '<div class="' + (ok ? "text-secondary" : "text-error") + '">' + (ok ? "✓" : "✕") + " " + esc(txt) + "</div>");
      let tools = [], kbs = [];
      try { tools = await api("/v1/tools"); } catch (e) {}
      try { kbs = await api("/v1/knowledge-bases"); } catch (e) {}
      if (!tools.length && !kbs.length) { line(false, "No tools or knowledge connected yet -- configure them first."); return; }
      for (const t of tools) {
        try { const r = await api("/v1/tools/" + t.id + "/test", { method: "POST", body: { arguments: {} } });
          line(r.status === "succeeded", "Tool '" + t.name + "': " + r.status + (r.error ? " (" + r.error + ")" : "")); }
        catch (e) { line(false, "Tool '" + t.name + "' error"); }
      }
      for (const kb of kbs) {
        try { const hits = await api("/v1/knowledge-bases/" + kb.id + "/search", { method: "POST", body: { query: "opening hours", top_k: 2 } });
          line(true, "Knowledge '" + kb.name + "': " + hits.length + " result(s) for a sample query"); }
        catch (e) { line(false, "Knowledge '" + kb.name + "' error"); }
      }
      out.insertAdjacentHTML("beforeend", '<div class="mt-2 pt-2 border-t border-outline-variant/30 text-on-surface-variant">Configuration check complete.</div>');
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

/* ---- Phone numbers ------------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, bind, fmtDate } = V;

  views.numbers = async function () {
    app().innerHTML = layout("numbers", pageHeader("Phone Numbers",
      '<button id="new" class="' + C.btn + '">' + V.icon("add", 18) + "Provision</button>") +
      '<div id="list" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", showCreate);
    await refresh();
  };
  async function refresh() {
    const nums = await api("/v1/phone-numbers");
    const rows = (nums || []).map((n) =>
      "<tr><td class='" + C.td + "'>" + esc(n.number) + "</td><td class='" + C.td + "'>" + esc(n.provider) + "</td>" +
      "<td class='" + C.td + "'><span class='" + C.pill + "'>" + esc(n.status) + "</span></td>" +
      "<td class='" + C.td + "'>" + esc(n.agent_id || "-") + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='4'>No numbers yet.</td></tr>";
    document.getElementById("list").innerHTML =
      '<div class="' + C.card + '"><table class="w-full"><thead><tr>' +
      ["Number", "Provider", "Status", "Agent"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>";
  }
  function showCreate() {
    document.getElementById("list").insertAdjacentHTML("beforebegin",
      '<div id="box" class="' + C.card + ' mb-4"><div class="font-medium mb-3">Provision number</div>' +
      '<div class="grid md:grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Provider</label><input id="p_prov" class="' + C.input + '" placeholder="mock / exotel / twilio"/></div>' +
      '<div><label class="' + C.label + '">Number (E.164)</label><input id="p_num" class="' + C.input + '" placeholder="+911140000000"/></div>' +
      "</div><div class='mt-3 flex gap-2'><button id='p_save' class='" + C.btn + "'>Provision</button>" +
      "<button id='p_cancel' class='" + C.ghost + "'>Cancel</button></div></div>");
    bind("p_cancel", "click", () => document.getElementById("box").remove());
    bind("p_save", "click", async () => {
      try {
        await api("/v1/phone-numbers", { method: "POST", body: { provider: document.getElementById("p_prov").value.trim() || "mock", number: document.getElementById("p_num").value.trim() } });
        document.getElementById("box").remove(); toast("Number provisioned"); await refresh();
      } catch (e) { toast(e.message, "error"); }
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
    "call.transcript.ready": "Transcript ready",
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
  async function callDetail(id) {
    app().innerHTML = layout("calls",
      '<a href="#/calls" class="inline-flex items-center gap-1 text-sm text-on-surface-variant hover:text-on-surface mb-4">' + icon("arrow_back", 16) + "All Calls</a>" +
      '<div id="d" class="text-on-surface-variant">Loading...</div>');
    let call, events = [], tr = null;
    try { call = await api("/v1/calls/" + id); } catch (e) { toast(e.message, "error"); return; }
    try { events = await api("/v1/calls/" + id + "/events"); } catch (e) {}
    try { tr = await api("/v1/calls/" + id + "/transcript"); } catch (e) {}

    // ---- Header ---
    const header =
      '<div class="flex items-start justify-between gap-4 p-5 bg-surface-container-lowest rounded-xl border border-outline-variant/40 mb-6">' +
      '<div><div class="flex items-center gap-2 mb-1">' +
      '<span class="font-semibold text-lg">' + esc(call.from_number || "Unknown caller") + "</span>" +
      outcomeChip(call.outcome, call.status) + "</div>" +
      '<div class="text-sm text-on-surface-variant">' + fmtDate(call.created_at) + (call.language ? " · " + call.language : "") + (call.agent_id ? " · agent " + esc(call.agent_id.slice(0, 8)) : "") + "</div></div>" +
      '<div class="flex gap-2 shrink-0">' +
      (call.status !== "completed" ? '<a href="#/calls" onclick="event.preventDefault();fetch(\'/v1/calls/' + esc(id) + '/terminate\',{method:\'POST\',headers:{Authorization:\'Bearer \'+localStorage.getItem(\'vo_token\')}}).then(()=>location.reload())" class="' + C.ghost + ' text-xs">Terminate</a>' : "") +
      "</div></div>";

    // ---- KPI strip ---
    const kpis =
      '<div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">' +
      kpi("Status", statusDot(call.status) + esc(call.status)) +
      kpi("Duration", fmtDur(call.duration_ms)) +
      kpi("Cost", call.cost_estimate != null ? "INR " + call.cost_estimate : "—") +
      kpi("Disclosure", call.disclosure_played ? '<span class="text-secondary">Played</span>' : '<span class="text-on-surface-variant">Not played</span>') +
      "</div>";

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

    // ---- Timeline ---
    const evRows = (events || []).map((e) => {
      const dot = evtDot(e.event_type);
      return '<div class="flex items-start gap-3 py-2.5 border-b border-outline-variant/15 last:border-0">' +
        '<div class="flex items-center gap-2 w-36 shrink-0">' +
        '<span style="width:8px;height:8px;border-radius:9999px;background:' + dot + ';shrink-0"></span>' +
        '<span class="text-xs text-on-surface-variant truncate">' + fmtDate(e.created_at).slice(11) + "</span></div>" +
        '<div class="flex-1 text-sm">' + esc(evtLabel(e.event_type)) + "</div>" +
        '<div class="text-xs text-on-surface-variant w-16 text-right shrink-0">' + (e.latency_ms != null ? e.latency_ms + " ms" : "") + "</div></div>";
    }).join("") || '<div class="text-center py-6 text-sm text-on-surface-variant">No events recorded.</div>';

    document.getElementById("d").innerHTML = header + kpis +
      '<div class="grid lg:grid-cols-2 gap-6">' +
      '<div class="' + C.card + ' p-5"><div class="font-medium mb-4">Transcript</div>' +
      '<div class="space-y-1 max-h-[480px] overflow-y-auto">' + segHtml + "</div></div>" +
      '<div class="' + C.card + ' p-5"><div class="flex items-center justify-between mb-4">' +
      '<div class="font-medium">Timeline</div>' +
      '<div class="text-xs text-on-surface-variant">' + (events ? events.length : 0) + " events</div></div>" +
      '<div class="max-h-[480px] overflow-y-auto">' + evRows + "</div></div></div>";
  }

  function kpi(label, valueHtml) {
    return '<div class="' + C.card + ' p-4">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-1">' + esc(label) + "</div>" +
      '<div class="text-lg font-semibold">' + valueHtml + "</div></div>";
  }
})();

/* ---- Knowledge bases ----------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, app, toast, bind, icon } = V;

  const DOC_TEMPLATES = [
    { label: "Opening hours & schedule", placeholder: "We are open Monday to Saturday from 9 AM to 8 PM. We are closed on Sundays and national holidays." },
    { label: "Services & treatments", placeholder: "We offer general dentistry, root canal treatment, dental implants, braces, and teeth whitening." },
    { label: "Pricing & fees", placeholder: "Root canal: starting at INR 2,500. Dental implant: starting at INR 15,000. Consultation: INR 300." },
    { label: "Insurance & payments", placeholder: "We accept all major insurance TPAs. We accept cash, UPI, and all major credit/debit cards." },
    { label: "Appointment rules", placeholder: "Please bring your Aadhar card for the first visit. Arrive 10 minutes early to complete forms." },
    { label: "About the clinic", placeholder: "Apex Dental Clinic was founded by Dr. Ananya Sharma with 15 years of experience in cosmetic and restorative dentistry." },
    { label: "Custom", placeholder: "Write anything the agent should know..." },
  ];

  const STATUS_STYLE = {
    ready: { dot: "#006a61", label: "Ready" },
    indexing: { dot: "#4f46e5", label: "Indexing..." },
    pending: { dot: "#b45309", label: "Pending" },
    error: { dot: "#ba1a1a", label: "Error" },
  };

  views.knowledge = async function () {
    const header =
      '<div class="flex items-start justify-between mb-6"><div>' +
      '<h1 class="' + C.h1 + '">Knowledge</h1>' +
      '<p class="text-on-surface-variant mt-1 text-sm">Teach your agents what to say by uploading clinic information, FAQs, and policies.</p></div>' +
      '<button id="new_kb" class="' + C.btn + '">' + icon("add", 18) + ' New Knowledge Base</button></div>';
    app().innerHTML = layout("knowledge", header + '<div id="kb-list">Loading...</div>');
    bind("new_kb", "click", showCreateKB);
    await refresh();
  };

  async function refresh() {
    let kbs = [];
    try { kbs = await api("/v1/knowledge-bases"); } catch (e) {}

    if (!kbs || !kbs.length) {
      document.getElementById("kb-list").innerHTML =
        '<div class="' + C.card + ' text-center py-16">' +
        '<div class="text-primary-container mb-3">' + icon("menu_book", 44) + '</div>' +
        '<div class="text-lg font-medium">No knowledge bases yet</div>' +
        '<p class="text-sm text-on-surface-variant mt-1 mb-5 max-w-md mx-auto">' +
        'A knowledge base contains the information your agent uses to answer questions — opening hours, services, pricing, policies.</p>' +
        '<button id="ks_empty" class="' + C.btn + ' mx-auto">' + icon("add", 18) + ' Create knowledge base</button></div>';
      bind("ks_empty", "click", showCreateKB);
      return;
    }

    // Fetch documents for each KB in parallel.
    const docsByKB = {};
    await Promise.all(kbs.map(async (kb) => {
      try { docsByKB[kb.id] = await api("/v1/knowledge-bases/" + kb.id + "/documents"); }
      catch (_) { docsByKB[kb.id] = []; }
    }));

    document.getElementById("kb-list").innerHTML = kbs.map((kb) =>
      renderKB(kb, docsByKB[kb.id] || [])
    ).join("") +
    '<button id="new_kb2" class="' + C.ghost + ' mt-4">' + icon("add", 16) + ' New Knowledge Base</button>';
    bind("new_kb2", "click", showCreateKB);

    // Bind all per-KB and per-doc actions.
    document.querySelectorAll(".kb-add-doc").forEach((b) => b.addEventListener("click", () => showAddDoc(b.dataset.kb)));
    document.querySelectorAll(".kb-test").forEach((b) => b.addEventListener("click", () => showTest(b.dataset.kb, b.dataset.name)));
    document.querySelectorAll(".doc-delete").forEach((b) => b.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Remove this document? The agent will no longer have access to it.")) return;
      try {
        await api("/v1/knowledge-bases/" + b.dataset.kb + "/documents/" + b.dataset.doc, { method: "DELETE" });
        toast("Document removed"); await refresh();
      } catch (err) { toast(err.message, "error"); }
    }));
  }

  function renderKB(kb, docs) {
    const totalChunks = docs.reduce((n, d) => n + (d.chunk_count || 0), 0);
    const st = STATUS_STYLE;

    const docList = docs.length
      ? docs.map((d) => {
          const s = st[d.status] || st.pending;
          return '<div class="flex items-center justify-between py-2.5 border-b border-outline-variant/15 last:border-0 group">' +
            '<div class="flex items-center gap-3 min-w-0">' +
            '<span style="width:7px;height:7px;border-radius:9999px;background:' + s.dot + ';flex-shrink:0"></span>' +
            '<div class="min-w-0"><div class="text-sm font-medium truncate">' + esc(d.title) + '</div>' +
            '<div class="text-xs text-on-surface-variant">' + s.label +
            (d.chunk_count ? " · " + d.chunk_count + " chunks" : "") +
            (d.error ? " · " + esc(d.error) : "") + '</div></div></div>' +
            '<button class="doc-delete opacity-0 group-hover:opacity-100 transition-opacity text-on-surface-variant hover:text-error px-2 py-1 rounded" data-kb="' + esc(kb.id) + '" data-doc="' + esc(d.id) + '" title="Remove document">' +
            icon("delete", 16) + '</button></div>';
        }).join("")
      : '<div class="text-sm text-on-surface-variant py-4 text-center">No documents yet. Add one below.</div>';

    return '<div class="' + C.card + ' mb-5 p-0 overflow-hidden">' +
      '<div class="flex items-center justify-between px-5 py-4 border-b border-outline-variant/30">' +
      '<div><div class="font-medium">' + esc(kb.name) + '</div>' +
      '<div class="text-xs text-on-surface-variant mt-0.5">' +
      docs.length + ' document' + (docs.length === 1 ? '' : 's') +
      (totalChunks ? " · " + totalChunks + " indexed chunks" : "") + '</div></div>' +
      '<div class="flex gap-2">' +
      '<button class="kb-test ' + C.ghost + ' text-xs px-3 py-1.5" data-kb="' + esc(kb.id) + '" data-name="' + esc(kb.name) + '">Test retrieval</button>' +
      '<button class="kb-add-doc ' + C.btn + ' text-xs" data-kb="' + esc(kb.id) + '">' + icon("add", 16) + ' Add content</button>' +
      '</div></div>' +
      '<div class="px-5">' + docList + '</div></div>';
  }

  function showCreateKB() {
    const modal = openModal("New Knowledge Base",
      '<div class="space-y-4">' +
      '<div><label class="' + C.label + '">Name</label>' +
      '<input id="kb_name" class="' + C.input + '" placeholder="e.g. Clinic FAQ"/>' +
      '<p class="text-xs text-on-surface-variant mt-1">Give it a clear name so you know what it contains.</p></div>' +
      '</div>');
    modal.querySelector("#m_save").addEventListener("click", async () => {
      const name = document.getElementById("kb_name").value.trim();
      if (!name) return toast("Name required", "error");
      try { await api("/v1/knowledge-bases", { method: "POST", body: { name } }); modal.remove(); toast("Knowledge base created"); await refresh(); }
      catch (e) { toast(e.message, "error"); }
    });
  }

  function showAddDoc(kbId) {
    const tplOpts = DOC_TEMPLATES.map((t, i) =>
      '<option value="' + i + '">' + t.label + '</option>'
    ).join("");
    const modal = openModal("Add content",
      '<div class="space-y-4">' +
      '<div><label class="' + C.label + '">What type of content?</label>' +
      '<select id="doc_tpl" class="' + C.input + '">' + tplOpts + '</select></div>' +
      '<div><label class="' + C.label + '">Title</label><input id="doc_title" class="' + C.input + '" placeholder="Opening hours"/></div>' +
      '<div><label class="' + C.label + '">Content</label>' +
      '<textarea id="doc_text" rows="6" class="' + C.input + '" placeholder="Paste or type your clinic information here..."></textarea>' +
      '<p class="text-xs text-on-surface-variant mt-1">Write clearly and naturally. The agent will quote this verbatim when answering callers.</p></div>' +
      '</div>');
    const tplSel = document.getElementById("doc_tpl");
    const titleEl = document.getElementById("doc_title");
    const textEl = document.getElementById("doc_text");
    function applyTemplate(idx) {
      const t = DOC_TEMPLATES[idx];
      titleEl.value = t.label === "Custom" ? "" : t.label;
      textEl.placeholder = t.placeholder;
    }
    applyTemplate(0);
    tplSel.addEventListener("change", () => applyTemplate(parseInt(tplSel.value)));
    modal.querySelector("#m_save").addEventListener("click", async () => {
      const title = titleEl.value.trim();
      const text = textEl.value.trim();
      if (!title) return toast("Title required", "error");
      if (!text) return toast("Content required", "error");
      const btn = modal.querySelector("#m_save");
      btn.textContent = "Saving..."; btn.disabled = true;
      try {
        const d = await api("/v1/knowledge-bases/" + kbId + "/documents", { method: "POST", body: { title, text } });
        modal.remove();
        toast(d.status === "ready" ? "Document added and indexed" : "Document added (" + d.status + ")", d.status === "ready" ? "" : "error");
        await refresh();
      } catch (e) { toast(e.message, "error"); btn.textContent = "Save"; btn.disabled = false; }
    });
  }

  function showTest(kbId, kbName) {
    const modal = openModal("Test: " + kbName,
      '<p class="text-sm text-on-surface-variant mb-4">Ask a question as if you were a caller. See what the agent would retrieve and say back.</p>' +
      '<div class="flex gap-2 mb-4"><input id="tq" class="' + C.input + ' flex-1" placeholder="e.g. what are your opening hours?"/>' +
      '<button id="tgo" class="' + C.btn + '">Ask</button></div>' +
      '<div id="tres" class="space-y-2"></div>');
    async function run() {
      const q = document.getElementById("tq").value.trim();
      if (!q) return;
      const res = document.getElementById("tres");
      res.innerHTML = '<div class="text-sm text-on-surface-variant">Searching...</div>';
      try {
        const hits = await api("/v1/knowledge-bases/" + kbId + "/search", { method: "POST", body: { query: q, top_k: 5 } });
        if (!hits.length) {
          res.innerHTML = '<div class="' + C.card + ' text-sm text-on-surface-variant py-4 text-center">No relevant content found for this question. Try adding more documents or rephrasing.</div>';
          return;
        }
        res.innerHTML = '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant mb-2">Retrieved ' + hits.length + ' passage' + (hits.length === 1 ? '' : 's') + '</div>' +
          hits.map((h) =>
            '<div class="rounded-xl border border-outline-variant/40 p-4">' +
            '<div class="text-sm">' + esc(h.content) + '</div>' +
            '<div class="text-xs text-on-surface-variant mt-2 flex items-center gap-2">' +
            '<span>Relevance: ' + Math.round(h.score * 100) + '%</span>' +
            '<span class="inline-block w-24 h-1.5 rounded-full bg-surface-container"><span style="display:block;width:' + Math.round(h.score * 100) + '%;height:100%;border-radius:9999px;background:' + (h.score > 0.7 ? '#006a61' : h.score > 0.4 ? '#b45309' : '#c7c4d8') + '"></span></span>' +
            '</div></div>'
          ).join("") +
          '<div class="text-xs text-on-surface-variant mt-3 p-3 rounded-lg bg-surface-container">The agent would use the most relevant passage above to answer the caller. If results are poor, add more specific documents.</div>';
      } catch (e) { res.innerHTML = '<div class="text-sm text-error">' + esc(e.message) + '</div>'; }
    }
    document.getElementById("tgo").addEventListener("click", run);
    document.getElementById("tq").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
  }

  function openModal(title, bodyHtml) {
    const el = document.createElement("div");
    el.className = "fixed inset-0 z-40 flex items-start justify-center bg-black/30 p-6 overflow-auto";
    el.innerHTML =
      '<div class="bg-surface-container-lowest rounded-xl shadow-xl w-full max-w-lg mt-12 p-6">' +
      '<div class="flex items-center justify-between mb-4"><h2 class="text-lg font-semibold">' + esc(title) + '</h2>' +
      '<button id="m_close" class="text-on-surface-variant">' + icon("close", 20) + '</button></div>' +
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
    calendar: { icon: "calendar_month", color: "#4f46e5", label: "Calendar", desc: "Book appointments and manage scheduling" },
    human_transfer: { icon: "support_agent", color: "#006a61", label: "Human Transfer", desc: "Transfer calls to a human agent when needed" },
    webhook: { icon: "webhook", color: "#3130c0", label: "Webhook", desc: "Call an external API with a custom payload" },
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
      '<button id="new" class="' + C.btn + '">' + icon("add", 18) + ' New Tool</button></div>';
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
    const url = existing ? JSON.parse(existing || "{}").url || "" : "";
    const map = existing ? JSON.parse(existing || "{}").response_map || "" : "";
    return '<div class="mt-4 pt-4 border-t border-outline-variant/30">' +
      '<div class="text-sm font-medium mb-3">Webhook Configuration</div>' +
      '<label class="' + C.label + '">Endpoint URL</label>' +
      '<input id="t_url" class="' + C.input + ' mb-3" placeholder="https://api.example.com/book" value="' + esc(url) + '"/>' +
      '<label class="' + C.label + '">Response field to read (optional)</label>' +
      '<input id="t_rmap" class="' + C.input + '" placeholder="e.g. booking_id or data.id" value="' + esc(map) + '"/>' +
      '<p class="text-xs text-on-surface-variant mt-1">The agent will say the value of this field back to the caller after the call completes.</p></div>';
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
    const obj = {};
    if (url) obj.url = url.trim();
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
      '<div id="t_schema">' + schemaBuilder(null) + '</div>' +
      '</div>');
    document.getElementById("t_kind").addEventListener("change", () => {
      document.getElementById("t_wh").innerHTML = webhookConfigFields(document.getElementById("t_kind").value, null);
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
  const { api, esc, C, views, layout, pageHeader, app, toast, bind, fmtDate, metric } = V;

  views.billing = async function () {
    app().innerHTML = layout("billing", pageHeader("Billing") + '<div id="b" class="text-on-surface-variant">Loading…</div>');
    let plans = [], sub = {}, usage = {}, invoices = [];
    try { plans = await api("/v1/billing/plans"); } catch (e) {}
    try { sub = await api("/v1/billing/subscription"); } catch (e) {}
    try { usage = await api("/v1/billing/usage"); } catch (e) {}
    try { invoices = await api("/v1/billing/invoices"); } catch (e) {}

    const planCards = (plans || []).map((p) => {
      const on = p.id === sub.plan_id;
      return '<div class="' + C.card + (on ? " ring-2 ring-primary-container" : "") + '">' +
        '<div class="font-medium">' + esc(p.name) + (on ? ' <span class="' + C.pill + '">current</span>' : "") + "</div>" +
        '<div class="text-2xl font-semibold mt-1">INR ' + esc(p.monthly_inr) + '<span class="text-sm text-on-surface-variant">/mo</span></div>' +
        '<div class="text-sm text-on-surface-variant mt-1">' + esc(p.included_minutes) + " min included · INR " + esc(p.overage_inr_per_minute) + "/min overage</div>" +
        (on ? "" : '<button class="' + C.btn + ' mt-3 plan_pick" data-id="' + esc(p.id) + '">Switch to ' + esc(p.name) + "</button>") +
        "</div>";
    }).join("");

    const invRows = (invoices || []).map((i) =>
      "<tr><td class='" + C.td + "'>" + fmtDate(i.period_start) + " → " + fmtDate(i.period_end) + "</td>" +
      "<td class='" + C.td + "'>" + esc(i.plan_id) + "</td><td class='" + C.td + "'>" + esc(i.used_minutes) + "</td>" +
      "<td class='" + C.td + "'>INR " + esc(i.overage_inr) + "</td><td class='" + C.td + "'>INR " + esc(i.total_inr) + "</td>" +
      "<td class='" + C.td + "'><span class='" + C.pill + "'>" + esc(i.status) + "</span></td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='6'>No invoices yet.</td></tr>";

    document.getElementById("b").innerHTML =
      '<div class="grid grid-cols-2 md:grid-cols-3 gap-4 mb-6">' +
      metric("Current plan", (sub.plan_id || "-")) +
      metric("Unbilled minutes", usage.unbilled_minutes || 0) +
      metric("Unbilled cost (COGS)", "INR " + (usage.unbilled_cost_inr || 0)) +
      "</div>" +
      '<div class="grid md:grid-cols-3 gap-4 mb-6">' + planCards + "</div>" +
      '<div class="' + C.card + '"><div class="flex items-center justify-between mb-3">' +
      '<div class="font-medium">Invoices</div>' +
      '<button id="gen" class="' + C.ghost + '">' + V.icon("receipt", 18) + "Generate invoice</button></div>" +
      '<table class="w-full"><thead><tr>' +
      ["Period", "Plan", "Used min", "Overage", "Total", "Status"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + invRows + "</tbody></table></div>";

    document.querySelectorAll(".plan_pick").forEach((b) => b.addEventListener("click", async () => {
      try { await api("/v1/billing/subscription", { method: "POST", body: { plan_id: b.dataset.id } }); toast("Plan updated"); views.billing(); }
      catch (e) { toast(e.message, "error"); }
    }));
    bind("gen", "click", async () => {
      try { const inv = await api("/v1/billing/invoices/generate", { method: "POST", body: {} }); toast("Invoice INR " + inv.total_inr); views.billing(); }
      catch (e) { toast(e.message, "error"); }
    });
  };
})();

/* ---- Settings (members + compliance) ------------------------------------ */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, bind, fmtDate } = V;

  views.settings = async function () {
    app().innerHTML = layout("settings", pageHeader("Settings") + '<div id="s" class="text-on-surface-variant">Loading…</div>');
    let members = [];
    try { members = await api("/v1/members"); } catch (e) {}
    const rows = (members || []).map((m) =>
      "<tr><td class='" + C.td + "'>" + esc(m.email) + "</td><td class='" + C.td + "'><span class='" + C.pill + "'>" + esc(m.role) + "</span></td>" +
      "<td class='" + C.td + "'>" + fmtDate(m.created_at) + "</td>" +
      "<td class='" + C.td + "'><button class='text-error hover:underline mem_rm' data-id='" + esc(m.id) + "'>remove</button></td></tr>"
    ).join("");

    document.getElementById("s").innerHTML =
      '<div class="' + C.card + ' mb-6"><div class="font-medium mb-3">Team members</div>' +
      '<table class="w-full mb-4"><thead><tr>' + ["Email", "Role", "Added", ""].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table>" +
      '<div class="grid md:grid-cols-4 gap-2 items-end">' +
      '<div><label class="' + C.label + '">Email</label><input id="m_email" class="' + C.input + '" placeholder="teammate@clinic.com"/></div>' +
      '<div><label class="' + C.label + '">Password</label><input id="m_pass" class="' + C.input + '" placeholder="min 8 chars"/></div>' +
      '<div><label class="' + C.label + '">Role</label><select id="m_role" class="' + C.input + '">' +
      ["viewer", "analyst", "agent_manager", "admin", "owner"].map((r) => '<option value="' + r + '">' + r + "</option>").join("") + "</select></div>" +
      '<div><button id="m_add" class="' + C.btn + ' w-full justify-center">Invite</button></div></div></div>' +
      '<div class="' + C.card + '"><div class="font-medium mb-3">Compliance</div>' +
      '<p class="text-sm text-on-surface-variant mb-3">Purge data past its retention window (recordings 90d, transcripts 1yr).</p>' +
      '<button id="ret" class="' + C.ghost + '">' + V.icon("cleaning_services", 18) + "Run retention now</button></div>";

    bind("m_add", "click", async () => {
      const email = document.getElementById("m_email").value.trim();
      const password = document.getElementById("m_pass").value;
      const role = document.getElementById("m_role").value;
      try { await api("/v1/members", { method: "POST", body: { email, password, role } }); toast("Member invited"); views.settings(); }
      catch (e) { toast(e.message, "error"); }
    });
    bind("ret", "click", async () => {
      try { const r = await api("/v1/compliance/retention/run", { method: "POST" }); toast("Purged " + r.recordings_deleted + " recordings, " + r.transcripts_deleted + " transcripts"); }
      catch (e) { toast(e.message, "error"); }
    });
    document.querySelectorAll(".mem_rm").forEach((b) => b.addEventListener("click", async () => {
      try { await api("/v1/members/" + b.dataset.id, { method: "DELETE" }); toast("Removed"); views.settings(); }
      catch (e) { toast(e.message, "error"); }
    }));
  };
})();
