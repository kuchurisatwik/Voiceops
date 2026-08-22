"""Operator dashboard — a single dependency-free HTML page (R4).

Served same-origin from the control plane at ``/dashboard`` so it needs no CORS,
no build step, and no external assets. It authenticates with the existing
``/v1/auth/login`` endpoint, stores the bearer token in memory only, and renders
the calls list plus the analytics overview and routing read models.

Keeping the markup in a Python module (rather than a static file) means it ships
with the API image and is trivially testable via the app factory.
"""
from __future__ import annotations

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>VoiceOps Dashboard</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --ink:#e2e8f0; --muted:#94a3b8;
          --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --bad:#ef4444; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif;
         background:var(--bg); color:var(--ink); }
  header { padding:16px 24px; border-bottom:1px solid #334155; display:flex;
           align-items:center; justify-content:space-between; }
  h1 { font-size:18px; margin:0; }
  main { padding:24px; max-width:1100px; margin:0 auto; }
  .card { background:var(--card); border:1px solid #334155; border-radius:10px;
          padding:16px 20px; margin-bottom:20px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
          gap:12px; }
  .metric { background:#0b1220; border-radius:8px; padding:12px; }
  .metric .label { color:var(--muted); font-size:12px; }
  .metric .value { font-size:22px; font-weight:600; margin-top:4px; }
  table { width:100%; border-collapse:collapse; }
  th,td { text-align:left; padding:8px 10px; border-bottom:1px solid #334155;
          font-size:13px; }
  th { color:var(--muted); font-weight:500; }
  input,button { font:inherit; padding:9px 12px; border-radius:8px;
                 border:1px solid #334155; }
  input { background:#0b1220; color:var(--ink); width:100%; }
  button { background:var(--accent); color:#04222e; border:none; font-weight:600;
           cursor:pointer; }
  button.ghost { background:transparent; color:var(--ink); border:1px solid #334155; }
  .row { display:flex; gap:10px; align-items:center; }
  .login { max-width:360px; margin:60px auto; }
  .login label { display:block; margin:12px 0 4px; color:var(--muted); }
  .err { color:var(--bad); margin-top:10px; min-height:18px; }
  .pill { padding:2px 8px; border-radius:999px; font-size:12px; background:#0b1220; }
  .good { color:var(--ok); } .bad { color:var(--bad); } .warn { color:var(--warn); }
  .hidden { display:none; }
  h2 { font-size:15px; margin:0 0 12px; color:var(--muted);
       text-transform:uppercase; letter-spacing:.05em; }
</style>
</head>
<body>
<header>
  <h1>VoiceOps <span style="color:var(--muted);font-weight:400">Operator Dashboard</span></h1>
  <div id="who" class="row hidden">
    <span id="orgLabel" class="pill"></span>
    <button class="ghost" id="logout">Sign out</button>
  </div>
</header>
<main>
  <section id="loginView" class="login card">
    <h2>Sign in</h2>
    <label for="email">Email</label>
    <input id="email" type="email" autocomplete="username" />
    <label for="password">Password</label>
    <input id="password" type="password" autocomplete="current-password" />
    <div class="row" style="margin-top:16px">
      <button id="loginBtn">Sign in</button>
    </div>
    <div class="err" id="loginErr"></div>
  </section>

  <section id="appView" class="hidden">
    <div class="card">
      <h2>Overview</h2>
      <div class="grid" id="overviewGrid"></div>
    </div>
    <div class="card">
      <h2>Routing (LLM skip rate)</h2>
      <div class="grid" id="routingGrid"></div>
    </div>
    <div class="card">
      <div class="row" style="justify-content:space-between">
        <h2 style="margin:0">Recent calls</h2>
        <button class="ghost" id="refresh">Refresh</button>
      </div>
      <table>
        <thead><tr>
          <th>Created</th><th>Direction</th><th>Status</th><th>Outcome</th>
          <th>Lang</th><th>Duration</th><th>Cost (INR)</th>
        </tr></thead>
        <tbody id="callsBody"></tbody>
      </table>
    </div>
  </section>
</main>

<script>
(function () {
  var token = null;
  var $ = function (id) { return document.getElementById(id); };

  function show(view) {
    $("loginView").classList.toggle("hidden", view !== "login");
    $("appView").classList.toggle("hidden", view !== "app");
    $("who").classList.toggle("hidden", view !== "app");
  }

  function api(path) {
    return fetch(path, { headers: { "Authorization": "Bearer " + token } })
      .then(function (r) {
        if (!r.ok) throw new Error(path + " -> " + r.status);
        return r.json();
      });
  }

  function metric(label, value, cls) {
    return '<div class="metric"><div class="label">' + label +
      '</div><div class="value ' + (cls || "") + '">' + value + "</div></div>";
  }

  function fmtDur(ms) {
    if (!ms) return "-";
    var s = Math.round(ms / 1000);
    return Math.floor(s / 60) + "m " + (s % 60) + "s";
  }

  function renderOverview(d) {
    var band = d.avg_cost_per_minute_inr;
    var cls = band === 0 ? "" : (band <= 5 ? "good" : "bad");
    $("overviewGrid").innerHTML =
      metric("Calls", d.call_count) +
      metric("Avg duration", fmtDur(d.avg_duration_ms)) +
      metric("Total cost", "INR " + d.total_cost_inr) +
      metric("Cost / min", "INR " + d.avg_cost_per_minute_inr, cls) +
      metric("TTFA p50", d.ttfa_ms_p50 + " ms") +
      metric("TTFA p95", d.ttfa_ms_p95 + " ms");
  }

  function renderRouting(d) {
    var cls = d.llm_skip_pct >= 50 ? "good" : "warn";
    $("routingGrid").innerHTML =
      metric("Total turns", d.total_turns) +
      metric("LLM turns", d.llm_turns) +
      metric("LLM skipped", d.llm_skipped_turns) +
      metric("Skip rate", d.llm_skip_pct + "%", cls) +
      metric("Fallback turns", d.fallback_turns, d.fallback_turns ? "warn" : "");
  }

  function renderCalls(rows) {
    if (!rows.length) {
      $("callsBody").innerHTML =
        '<tr><td colspan="7" style="color:var(--muted)">No calls yet.</td></tr>';
      return;
    }
    $("callsBody").innerHTML = rows.map(function (c) {
      return "<tr><td>" + (c.created_at || "").replace("T", " ").slice(0, 19) +
        "</td><td>" + c.direction + "</td><td>" + c.status +
        "</td><td>" + (c.outcome || "-") + "</td><td>" + (c.language || "-") +
        "</td><td>" + fmtDur(c.duration_ms) +
        "</td><td>" + (c.cost_estimate != null ? c.cost_estimate : "-") +
        "</td></tr>";
    }).join("");
  }

  function loadAll() {
    Promise.all([
      api("/v1/analytics/overview").then(renderOverview).catch(function(){}),
      api("/v1/analytics/routing").then(renderRouting).catch(function(){}),
      api("/v1/calls").then(renderCalls).catch(function(){})
    ]);
  }

  function login() {
    $("loginErr").textContent = "";
    fetch("/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("email").value, password: $("password").value })
    }).then(function (r) {
      if (!r.ok) throw new Error("Invalid credentials");
      return r.json();
    }).then(function (data) {
      token = data.access_token;
      $("orgLabel").textContent = "org " + data.organization_id.slice(0, 8);
      show("app");
      loadAll();
    }).catch(function (e) {
      $("loginErr").textContent = e.message;
    });
  }

  $("loginBtn").addEventListener("click", login);
  $("password").addEventListener("keydown", function (e) {
    if (e.key === "Enter") login();
  });
  $("refresh").addEventListener("click", loadAll);
  $("logout").addEventListener("click", function () {
    token = null; show("login");
  });
  show("login");
})();
</script>
</body>
</html>
"""
