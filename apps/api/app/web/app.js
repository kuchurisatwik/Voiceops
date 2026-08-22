/* VoiceOps operator console — dependency-free SPA (Stitch design, real API).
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
      '<p class="text-lg mt-6 italic text-on-surface">"AI voice agents for Indian clinics — Telugu, Hindi & English, at INR 3-4 a minute."</p>' +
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
  const { api, esc, C, views, layout, app, fmtDur, bind } = V;

  let curRange = "7d";
  // Which time-series lines are visible.
  const series = { calls: true, successful: true, goal_completed: true, transfers: true, failed: false };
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

  function trend(kpi, unit) {
    if (!kpi || kpi.delta_pct == null) return '<span class="text-xs text-on-surface-variant">— vs prev</span>';
    const up = kpi.delta_pct > 0;
    const good = kpi.good;
    const cls = good == null ? "text-on-surface-variant" : (good ? "text-secondary" : "text-error");
    const arrow = up ? "arrow_upward" : "arrow_downward";
    return '<span class="text-xs ' + cls + ' inline-flex items-center gap-0.5">' +
      V.icon(arrow, 14) + Math.abs(kpi.delta_pct) + "% vs prev</span>";
  }

  function kpiCard(label, valueHtml, kpi, unit, contextHtml) {
    return '<div class="' + C.card + ' shadow-sm">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant">' + esc(label) + "</div>" +
      '<div class="text-3xl font-semibold mt-2">' + valueHtml + "</div>" +
      '<div class="mt-1 flex items-center justify-between gap-2">' + trend(kpi, unit) +
      (contextHtml ? '<span class="text-xs text-on-surface-variant">' + contextHtml + "</span>" : "") +
      "</div></div>";
  }

  function pct(v) { return (v == null ? "—" : v + "%"); }

  function costCard(k) {
    const v = k.value;
    const statusText = { below: "below target", warn: "near limit", over: "over target", na: "no data yet" }[k.status];
    const statusCls = { below: "text-secondary", warn: "text-[#b45309]", over: "text-error", na: "text-on-surface-variant" }[k.status];
    const mark = k.status === "below" ? "✓" : (k.status === "over" ? "✕" : "");
    const value = v == null ? "—" : "₹" + v.toFixed(2);
    return '<div class="' + C.card + ' shadow-sm">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant">Avg Cost / Minute</div>' +
      '<div class="text-3xl font-semibold mt-2">' + value + (v == null ? "" : '<span class="text-sm text-on-surface-variant"> / min</span>') + "</div>" +
      '<div class="mt-1 text-xs ' + statusCls + '">Target ₹' + k.target.toFixed(2) + " " + mark + " " + statusText + "</div>" +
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

    let svg = '<svg viewBox="0 0 ' + W + " " + H + '" class="w-full" style="height:240px">';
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
      '<h1 class="' + C.h1 + '">Voice Operations</h1>' +
      '<p class="text-on-surface-variant mt-1">Monitor your AI agents, business outcomes, and call performance.</p></div>' +
      rangeSelector() + "</div>";
    app().innerHTML = layout("overview", header + '<div id="ov" class="text-on-surface-variant">Loading…</div>');
    bindRange();

    let d;
    try { d = await api("/v1/analytics/business?range=" + curRange); }
    catch (e) { document.getElementById("ov").textContent = e.message; return; }

    const k = d.kpis;
    const kpis =
      '<div class="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">' +
      kpiCard("Calls Handled", k.calls_handled.value, k.calls_handled) +
      kpiCard("Goal Completion", pct(k.goal_completion_rate.value), k.goal_completion_rate) +
      kpiCard("AI Containment", pct(k.containment_rate.value), k.containment_rate,
              null, "no human needed") +
      kpiCard("Successful Calls", k.successful_calls.value, k.successful_calls) +
      costCard(k.avg_cost_per_minute) +
      kpiCard("Cost / Successful", k.cost_per_successful_outcome.value == null ? "—" : "₹" + k.cost_per_successful_outcome.value,
              k.cost_per_successful_outcome) +
      kpiCard("Avg Call Duration", fmtDur(k.avg_call_duration_ms.value), k.avg_call_duration_ms) +
      '<div class="' + C.card + ' shadow-sm ' + (k.agents_needing_attention.value ? "ring-1 ring-error/40" : "") + '">' +
      '<div class="text-xs font-medium uppercase tracking-wide text-on-surface-variant">Agents Needing Attention</div>' +
      '<div class="text-3xl font-semibold mt-2 ' + (k.agents_needing_attention.value ? "text-error" : "") + '">' + k.agents_needing_attention.value + "</div>" +
      '<div class="mt-1 text-xs text-on-surface-variant">' + (k.agents_needing_attention.value ? "review below" : "all healthy") + "</div></div>" +
      "</div>";

    const perf =
      '<div class="' + C.card + ' mb-6"><div class="flex items-center justify-between mb-4">' +
      '<div class="font-medium">Call Performance</div>' +
      '<div class="flex flex-wrap gap-1.5" id="legend">' + chartLegend() + "</div></div>" +
      '<div id="chart">' + chart(d.timeseries.buckets) + "</div></div>";

    document.getElementById("ov").innerHTML =
      kpis + perf + alertsSection(d.alerts) +
      '<div class="grid lg:grid-cols-2 gap-6 mb-6">' + agentSection(d.agents) + goalSection(d.goals) + "</div>" +
      recentSection(d.recent_calls);

    bindLegend(d.timeseries.buckets);
    bindAlertActions();
  };

  function alertsSection(alerts) {
    if (!alerts || !alerts.length) return "";
    const items = alerts.map((a) => {
      const border = a.severity === "high" ? "border-error/50" : "border-[#b45309]/40";
      const ic = a.severity === "high" ? "error" : "warning";
      const icCls = a.severity === "high" ? "text-error" : "text-[#b45309]";
      return '<div class="' + C.card + ' ' + border + ' flex items-start justify-between gap-4">' +
        '<div class="flex items-start gap-3"><span class="' + icCls + '">' + V.icon(ic, 22) + "</span>" +
        '<div><div class="font-medium">' + esc(a.title) + "</div>" +
        '<div class="text-sm text-on-surface-variant mt-0.5">' + esc(a.detail) + "</div></div></div>" +
        '<a href="' + esc(a.action.href) + '" class="' + C.ghost + ' shrink-0">' + esc(a.action.label) + "</a></div>";
    }).join("");
    return '<div class="mb-6"><div class="font-medium mb-3 flex items-center gap-2">' + V.icon("notifications_active", 20) +
      "Needs Attention</div>" + '<div class="space-y-3">' + items + "</div></div>";
  }

  function agentSection(agents) {
    const rows = (agents || []).map((a) =>
      "<tr" + (a.needs_attention ? " class='bg-error/5'" : "") + ">" +
      "<td class='" + C.td + "'><a class='text-primary-container hover:underline' href='#/agents/" + esc(a.agent_id) + "'>" + esc(a.name) + "</a>" +
      (a.needs_attention ? ' <span class="text-error">' + V.icon("warning", 14) + "</span>" : "") + "</td>" +
      "<td class='" + C.td + "'>" + a.calls + "</td>" +
      "<td class='" + C.td + "'>" + a.success_rate + "%</td>" +
      "<td class='" + C.td + "'>" + a.goal_completion + "%</td>" +
      "<td class='" + C.td + "'>" + a.containment + "%</td>" +
      "<td class='" + C.td + "'>" + (a.cost_per_min == null ? "—" : "₹" + a.cost_per_min) + "</td>" +
      "<td class='" + C.td + "'>" + healthBar(a.health) + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='7'>No agent activity in this period.</td></tr>";
    return '<div class="' + C.card + '"><div class="font-medium mb-3">Agent Performance</div>' +
      '<div class="overflow-x-auto"><table class="w-full">' +
      "<thead><tr>" + ["Agent", "Calls", "Success", "Goal", "Contain", "Cost/min", "Health"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div></div>";
  }

  function goalSection(goals) {
    const rows = (goals || []).map((g) => {
      const color = g.completion_rate >= 80 ? "#006a61" : (g.completion_rate >= 50 ? "#b45309" : "#ba1a1a");
      return '<div class="mb-3"><div class="flex justify-between text-sm mb-1"><span>' + esc(g.name) + "</span>" +
        '<span class="text-on-surface-variant">' + g.completion_rate + "% · " + g.completed + "/" + g.total + "</span></div>" +
        '<div style="height:8px;border-radius:9999px;background:#e5eeff"><div style="width:' + g.completion_rate +
        '%;height:8px;border-radius:9999px;background:' + color + '"></div></div></div>';
    }).join("") || '<div class="text-sm text-on-surface-variant">No goal outcomes yet.</div>';
    return '<div class="' + C.card + '"><div class="font-medium mb-3">Goal Performance</div>' + rows + "</div>";
  }

  function recentSection(calls) {
    const rows = (calls || []).map((c) =>
      "<tr><td class='" + C.td + "'>" + esc(c.caller) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.agent) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.goal) + "</td>" +
      "<td class='" + C.td + "'>" + outcomeBadge(c.outcome) + "</td>" +
      "<td class='" + C.td + "'>" + fmtDur(c.duration_ms) + "</td>" +
      "<td class='" + C.td + "'>" + (c.cost == null ? "—" : "₹" + c.cost) + "</td>" +
      "<td class='" + C.td + "'>" + V.fmtDate(c.time) + "</td>" +
      "<td class='" + C.td + "'><a class='text-primary-container hover:underline' href='#/calls/" + esc(c.id) + "'>view</a></td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='8'>No calls yet.</td></tr>";
    return '<div class="' + C.card + '"><div class="font-medium mb-3">Recent Calls</div>' +
      '<div class="overflow-x-auto"><table class="w-full">' +
      "<thead><tr>" + ["Caller", "Agent", "Goal", "Outcome", "Duration", "Cost", "Time", ""].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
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

/* ---- Agents (list / create / detail + deploy + goals) ------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, bind, fmtDate } = V;

  views.agents = async function (params) {
    if (params && params[0]) return agentDetail(params[0]);
    app().innerHTML = layout("agents", pageHeader("Agents",
      '<button id="new" class="' + C.btn + '">' + V.icon("add", 18) + "New agent</button>") +
      '<div id="list" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", showCreate);
    await refresh();
  };

  async function refresh() {
    const agents = await api("/v1/agents");
    const rows = (agents || []).map((a) =>
      "<tr><td class='" + C.td + "'><a class='text-primary-container hover:underline' href='#/agents/" + esc(a.id) + "'>" + esc(a.name) + "</a></td>" +
      "<td class='" + C.td + "'>" + esc(a.description || "-") + "</td>" +
      "<td class='" + C.td + "'><span class='" + C.pill + "'>" + esc(a.status) + "</span></td>" +
      "<td class='" + C.td + "'>" + fmtDate(a.created_at) + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='4'>No agents yet — create one.</td></tr>";
    document.getElementById("list").innerHTML =
      '<div class="' + C.card + '"><table class="w-full"><thead><tr>' +
      ["Name", "Description", "Status", "Created"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>";
  }

  function showCreate() {
    const box = document.getElementById("list");
    box.insertAdjacentHTML("beforebegin",
      '<div id="createBox" class="' + C.card + ' mb-4">' +
      '<div class="font-medium mb-3">New agent</div>' +
      '<div class="grid md:grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Name</label><input id="a_name" class="' + C.input + '" placeholder="Front Desk"/></div>' +
      '<div><label class="' + C.label + '">Description</label><input id="a_desc" class="' + C.input + '" placeholder="Clinic receptionist"/></div>' +
      "</div>" +
      '<div class="mt-3 flex gap-2"><button id="a_save" class="' + C.btn + '">Create</button>' +
      '<button id="a_cancel" class="' + C.ghost + '">Cancel</button></div></div>');
    bind("a_cancel", "click", () => document.getElementById("createBox").remove());
    bind("a_save", "click", async () => {
      const name = document.getElementById("a_name").value.trim();
      if (!name) return toast("Name is required", "error");
      try {
        await api("/v1/agents", { method: "POST", body: { name, description: document.getElementById("a_desc").value.trim() || null } });
        document.getElementById("createBox").remove();
        toast("Agent created");
        await refresh();
      } catch (e) { toast(e.message, "error"); }
    });
  }

  async function agentDetail(id) {
    app().innerHTML = layout("agents",
      '<a href="#/agents" class="text-sm text-primary-container hover:underline">← All agents</a>' +
      '<div id="detail" class="mt-3 text-on-surface-variant">Loading…</div>');
    let agent, numbers = [], goals = [];
    try { agent = await api("/v1/agents/" + id); } catch (e) { toast(e.message, "error"); return; }
    try { numbers = await api("/v1/phone-numbers"); } catch (e) {}
    try { goals = await api("/v1/goals?agent_id=" + id); } catch (e) {}

    const numOpts = (numbers || []).map((n) => '<option value="' + esc(n.id) + '">' + esc(n.number) + " (" + esc(n.status) + ")</option>").join("");
    const goalRows = (goals || []).map((g) =>
      "<tr><td class='" + C.td + "'>" + esc(g.name) + "</td><td class='" + C.td + "'>" + esc(g.description || "-") + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='2'>No goals yet.</td></tr>";

    document.getElementById("detail").innerHTML =
      '<div class="flex items-center justify-between mb-4"><div>' +
      '<h1 class="' + C.h1 + '">' + esc(agent.name) + "</h1>" +
      '<div class="text-sm text-on-surface-variant mt-1">' + esc(agent.description || "") +
      ' · <span class="' + C.pill + '">' + esc(agent.status) + "</span></div></div></div>" +
      '<div class="grid md:grid-cols-2 gap-4">' +
      '<div class="' + C.card + '"><div class="font-medium mb-3">Deploy</div>' +
      (numOpts ? '<label class="' + C.label + '">Phone number</label><select id="d_num" class="' + C.input + '">' + numOpts + "</select>" +
        '<button id="deploy" class="' + C.btn + ' mt-3">Deploy agent</button>'
        : '<div class="text-sm">Add a phone number first (Phone Numbers tab).</div>') +
      "</div>" +
      '<div class="' + C.card + '"><div class="font-medium mb-3">Goals</div>' +
      '<table class="w-full mb-3"><tbody>' + goalRows + "</tbody></table>" +
      '<div class="flex gap-2"><input id="g_name" class="' + C.input + '" placeholder="goal name e.g. book_appointment"/>' +
      '<button id="g_add" class="' + C.btn + '">Add</button></div></div>' +
      "</div>";

    bind("deploy", "click", async () => {
      try {
        const r = await api("/v1/agents/" + id + "/deploy", { method: "POST", body: { phone_number_id: document.getElementById("d_num").value } });
        toast("Deployed v" + r.version + " (" + r.status + ")");
        agentDetail(id);
      } catch (e) { toast(e.message, "error"); }
    });
    bind("g_add", "click", async () => {
      const name = document.getElementById("g_name").value.trim();
      if (!name) return toast("Goal name required", "error");
      try { await api("/v1/goals", { method: "POST", body: { agent_id: id, name } }); toast("Goal added"); agentDetail(id); }
      catch (e) { toast(e.message, "error"); }
    });
  }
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
  const { api, esc, C, views, layout, pageHeader, app, toast, fmtDur, fmtDate } = V;

  views.calls = async function (params) {
    if (params && params[0]) return callDetail(params[0]);
    app().innerHTML = layout("calls", pageHeader("Calls") + '<div id="list" class="text-on-surface-variant">Loading…</div>');
    const calls = await api("/v1/calls");
    const rows = (calls || []).map((c) =>
      "<tr><td class='" + C.td + "'>" + fmtDate(c.created_at) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.direction) + "</td><td class='" + C.td + "'>" + esc(c.status) + "</td>" +
      "<td class='" + C.td + "'>" + esc(c.outcome || "-") + "</td><td class='" + C.td + "'>" + esc(c.language || "-") + "</td>" +
      "<td class='" + C.td + "'>" + fmtDur(c.duration_ms) + "</td><td class='" + C.td + "'>" + (c.cost_estimate != null ? c.cost_estimate : "-") + "</td>" +
      "<td class='" + C.td + "'><a class='text-primary-container hover:underline' href='#/calls/" + esc(c.id) + "'>view</a></td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='8'>No calls yet.</td></tr>";
    document.getElementById("list").innerHTML =
      '<div class="' + C.card + '"><table class="w-full"><thead><tr>' +
      ["Created", "Direction", "Status", "Outcome", "Lang", "Duration", "Cost", ""].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>";
  };

  async function callDetail(id) {
    app().innerHTML = layout("calls",
      '<a href="#/calls" class="text-sm text-primary-container hover:underline">← All calls</a>' +
      '<div id="d" class="mt-3 text-on-surface-variant">Loading…</div>');
    let call, events = [], tr = null;
    try { call = await api("/v1/calls/" + id); } catch (e) { toast(e.message, "error"); return; }
    try { events = await api("/v1/calls/" + id + "/events"); } catch (e) {}
    try { tr = await api("/v1/calls/" + id + "/transcript"); } catch (e) {}

    const evRows = (events || []).map((e) =>
      "<tr><td class='" + C.td + "'>" + fmtDate(e.created_at) + "</td><td class='" + C.td + "'>" + esc(e.event_type) + "</td>" +
      "<td class='" + C.td + "'>" + (e.latency_ms != null ? e.latency_ms + " ms" : "-") + "</td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='3'>No events.</td></tr>";

    let segHtml = "<div class='text-sm text-on-surface-variant'>No transcript.</div>";
    if (tr && tr.segments_json) {
      try {
        const segs = JSON.parse(tr.segments_json);
        segHtml = segs.map((s) =>
          "<div class='mb-2'><span class='" + C.pill + "'>" + esc(s.speaker) + " · " + esc(s.language || "") + "</span> " + esc(s.text) + "</div>"
        ).join("") || segHtml;
      } catch (e) {}
    }

    document.getElementById("d").innerHTML =
      '<h1 class="' + C.h1 + ' mb-4">Call ' + esc(id.slice(0, 8)) + "</h1>" +
      '<div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">' +
      V.metric("Status", call.status) + V.metric("Outcome", call.outcome || "-") +
      V.metric("Duration", fmtDur(call.duration_ms)) + V.metric("Cost (INR)", call.cost_estimate != null ? call.cost_estimate : "-") +
      "</div>" +
      '<div class="grid md:grid-cols-2 gap-4">' +
      '<div class="' + C.card + '"><div class="font-medium mb-3">Transcript</div>' + segHtml + "</div>" +
      '<div class="' + C.card + '"><div class="font-medium mb-3">Timeline</div>' +
      '<table class="w-full"><thead><tr>' + ["Time", "Event", "Latency"].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + evRows + "</tbody></table></div></div>";
  }
})();

/* ---- Knowledge bases ----------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, bind } = V;

  views.knowledge = async function () {
    app().innerHTML = layout("knowledge", pageHeader("Knowledge",
      '<button id="new" class="' + C.btn + '">' + V.icon("add", 18) + "New base</button>") +
      '<div id="list" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", showCreate);
    await refresh();
  };
  async function refresh() {
    const kbs = await api("/v1/knowledge-bases");
    const cards = (kbs || []).map((kb) =>
      '<div class="' + C.card + ' mb-3"><div class="flex items-center justify-between">' +
      '<div class="font-medium">' + esc(kb.name) + "</div></div>" +
      '<div class="mt-3 grid md:grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Add document</label>' +
      '<input class="' + C.input + ' mb-2 kb_title" placeholder="title" data-kb="' + esc(kb.id) + '"/>' +
      '<textarea class="' + C.input + ' kb_text" rows="2" placeholder="document text…" data-kb="' + esc(kb.id) + '"></textarea>' +
      '<button class="' + C.btn + ' mt-2 kb_upload" data-kb="' + esc(kb.id) + '">Upload</button></div>' +
      '<div><label class="' + C.label + '">Test retrieval</label>' +
      '<input class="' + C.input + ' mb-2 kb_q" placeholder="what are your hours?" data-kb="' + esc(kb.id) + '"/>' +
      '<button class="' + C.ghost + ' kb_search" data-kb="' + esc(kb.id) + '">Search</button>' +
      '<div class="mt-2 text-sm kb_res" id="res_' + esc(kb.id) + '"></div></div></div></div>'
    ).join("") || '<div class="' + C.card + '">No knowledge bases yet.</div>';
    document.getElementById("list").innerHTML = cards;

    document.querySelectorAll(".kb_upload").forEach((b) => b.addEventListener("click", async () => {
      const kb = b.dataset.kb;
      const title = document.querySelector('.kb_title[data-kb="' + kb + '"]').value.trim();
      const text = document.querySelector('.kb_text[data-kb="' + kb + '"]').value.trim();
      if (!title || !text) return toast("Title and text required", "error");
      try {
        const d = await api("/v1/knowledge-bases/" + kb + "/documents", { method: "POST", body: { title, text } });
        toast("Document " + d.status);
      } catch (e) { toast(e.message, "error"); }
    }));
    document.querySelectorAll(".kb_search").forEach((b) => b.addEventListener("click", async () => {
      const kb = b.dataset.kb;
      const query = document.querySelector('.kb_q[data-kb="' + kb + '"]').value.trim();
      try {
        const hits = await api("/v1/knowledge-bases/" + kb + "/search", { method: "POST", body: { query, top_k: 3 } });
        const el = document.getElementById("res_" + kb);
        el.innerHTML = (hits || []).length
          ? hits.map((h) => '<div class="mb-1">' + esc(h.content) + ' <span class="text-on-surface-variant">(' + h.score + ")</span></div>").join("")
          : '<div class="text-on-surface-variant">No matches.</div>';
      } catch (e) { toast(e.message, "error"); }
    }));
  }
  function showCreate() {
    document.getElementById("list").insertAdjacentHTML("beforebegin",
      '<div id="box" class="' + C.card + ' mb-4"><div class="font-medium mb-3">New knowledge base</div>' +
      '<input id="kb_name" class="' + C.input + '" placeholder="Clinic FAQ"/>' +
      "<div class='mt-3 flex gap-2'><button id='kb_save' class='" + C.btn + "'>Create</button>" +
      "<button id='kb_cancel' class='" + C.ghost + "'>Cancel</button></div></div>");
    bind("kb_cancel", "click", () => document.getElementById("box").remove());
    bind("kb_save", "click", async () => {
      const name = document.getElementById("kb_name").value.trim();
      if (!name) return toast("Name required", "error");
      try { await api("/v1/knowledge-bases", { method: "POST", body: { name } }); document.getElementById("box").remove(); toast("Created"); await refresh(); }
      catch (e) { toast(e.message, "error"); }
    });
  }
})();

/* ---- Tools --------------------------------------------------------------- */
(function () {
  const V = window.__vo;
  const { api, esc, C, views, layout, pageHeader, app, toast, bind } = V;

  views.tools = async function () {
    app().innerHTML = layout("tools", pageHeader("Tools",
      '<button id="new" class="' + C.btn + '">' + V.icon("add", 18) + "New tool</button>") +
      '<div id="list" class="text-on-surface-variant">Loading…</div>');
    bind("new", "click", showCreate);
    await refresh();
  };
  async function refresh() {
    const tools = await api("/v1/tools");
    const rows = (tools || []).map((t) =>
      "<tr><td class='" + C.td + "'>" + esc(t.name) + "</td><td class='" + C.td + "'><span class='" + C.pill + "'>" + esc(t.kind) + "</span></td>" +
      "<td class='" + C.td + "'>" + (t.enabled ? "enabled" : "disabled") + "</td><td class='" + C.td + "'>INR " + esc(t.cost_inr) + "</td>" +
      "<td class='" + C.td + "'><button class='text-primary-container hover:underline tool_test' data-id='" + esc(t.id) + "'>test</button></td></tr>"
    ).join("") || "<tr><td class='" + C.td + "' colspan='5'>No tools yet.</td></tr>";
    document.getElementById("list").innerHTML =
      '<div class="' + C.card + '"><table class="w-full"><thead><tr>' +
      ["Name", "Kind", "State", "Cost", ""].map((h) => "<th class='" + C.th + "'>" + h + "</th>").join("") +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>";
    document.querySelectorAll(".tool_test").forEach((b) => b.addEventListener("click", async () => {
      try {
        const r = await api("/v1/tools/" + b.dataset.id + "/test", { method: "POST", body: { arguments: {} } });
        toast("Test: " + r.status + (r.error ? " (" + r.error + ")" : ""), r.status === "succeeded" ? "" : "error");
      } catch (e) { toast(e.message, "error"); }
    }));
  }
  function showCreate() {
    document.getElementById("list").insertAdjacentHTML("beforebegin",
      '<div id="box" class="' + C.card + ' mb-4"><div class="font-medium mb-3">New tool</div>' +
      '<div class="grid md:grid-cols-2 gap-3">' +
      '<div><label class="' + C.label + '">Name</label><input id="t_name" class="' + C.input + '" placeholder="book_appointment"/></div>' +
      '<div><label class="' + C.label + '">Kind</label><select id="t_kind" class="' + C.input + '">' +
      '<option value="calendar">calendar</option><option value="human_transfer">human_transfer</option><option value="webhook">webhook</option></select></div>' +
      "</div><div class='mt-3 flex gap-2'><button id='t_save' class='" + C.btn + "'>Create</button>" +
      "<button id='t_cancel' class='" + C.ghost + "'>Cancel</button></div></div>");
    bind("t_cancel", "click", () => document.getElementById("box").remove());
    bind("t_save", "click", async () => {
      const name = document.getElementById("t_name").value.trim();
      if (!name) return toast("Name required", "error");
      try {
        await api("/v1/tools", { method: "POST", body: { name, kind: document.getElementById("t_kind").value } });
        document.getElementById("box").remove(); toast("Tool created"); await refresh();
      } catch (e) { toast(e.message, "error"); }
    });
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
