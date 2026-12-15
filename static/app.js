"use strict";
// wake-on-demand dashboard – plain JS, no build step.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SERVER_FIELDS = ["broadcast", "wake_port", "wake_packets", "wake_packet_interval", "timeout", "check_interval", "wake_cooldown", "reachable_cache_seconds"];
const NUMERIC = new Set(SERVER_FIELDS.filter((f) => f !== "broadcast"));

let currentTab = "overview";
let overviewTimer = null;
let logTimer = null;
let logSeq = 0;
let logLines = [];
let histOldest = null;
let defaults = {};

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: { "X-Requested-With": "wake-dashboard" }, credentials: "same-origin" };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch("api/" + path, init);
  let data = {};
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (res.status === 401 && path !== "login") { showLogin(); throw new Error("Login required"); }
  if (!res.ok || data.ok === false) throw new Error(data.error || res.statusText);
  return data;
}

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3000);
}

function ago(ts) {
  if (!ts) return "–";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return Math.round(s) + "s ago";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return Math.round(s / 86400) + " d ago";
}
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString();
const fmtClock = (ts) => new Date(ts * 1000).toLocaleTimeString();

// ---------------------------------------------------------------- auth ----
function showLogin(hint) {
  stopTimers();
  $("#main").classList.add("hidden");
  $("#login").classList.remove("hidden");
  if (hint) $("#loginHint").textContent = hint;
  $("#password").focus();
}

function showMain() {
  $("#login").classList.add("hidden");
  $("#main").classList.remove("hidden");
  switchTab(location.hash.slice(1) || "overview");
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  try {
    await api("login", { method: "POST", body: { password: $("#password").value } });
    $("#password").value = "";
    showMain();
  } catch (err) { $("#loginError").textContent = err.message; }
});

$("#logout").addEventListener("click", async () => {
  await api("logout", { method: "POST" }).catch(() => {});
  showLogin("Signed out.");
});

// ---------------------------------------------------------------- tabs ----
function stopTimers() {
  clearInterval(overviewTimer); clearInterval(logTimer);
  overviewTimer = logTimer = null;
}

function switchTab(tab) {
  if (!["overview", "history", "logs", "settings"].includes(tab)) tab = "overview";
  currentTab = tab;
  history.replaceState(null, "", "#" + tab);
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $$("main > section").forEach((s) => s.classList.toggle("hidden", s.id !== "tab-" + tab));
  stopTimers();
  if (tab === "overview") { loadOverview(); overviewTimer = setInterval(loadOverview, 5000); }
  if (tab === "history") loadHistory(true);
  if (tab === "logs") { pollLogs(); logTimer = setInterval(pollLogs, 2000); }
  if (tab === "settings") loadSettings();
}
$$("nav button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// ------------------------------------------------------------ overview ----
async function loadOverview() {
  let d;
  try { d = await api("overview"); } catch (_) { return; }
  const notices = [];
  if (!d.history_persistent) notices.push("Wake history is kept in memory only (data folder not writable) and is lost on restart. Mount the config folder writable – see README.");
  if (!d.config_writable) notices.push("The config file is read-only, so settings can't be saved from here. Mount it without <code>:ro</code>.");
  $("#notices").innerHTML = notices.map((n) => `<div class="notice warn">${n}</div>`).join("");

  const st = d.stats;
  let wakes24 = 0, wakes7 = 0, timeouts = 0, boots = [];
  Object.values(st.servers).forEach((s) => {
    wakes24 += s.wakes_24h || 0; wakes7 += s.wakes_7d || 0; timeouts += s.timeouts_7d || 0;
    if (s.avg_boot_7d) boots.push(s.avg_boot_7d);
  });
  const avgBoot = boots.length ? (boots.reduce((a, b) => a + b, 0) / boots.length).toFixed(1) + " s" : "–";
  $("#stats").innerHTML = [
    [wakes24, "Wakes (24 h)"], [wakes7, "Wakes (7 days)"], [avgBoot, "Avg. boot time (7 days)"],
    [timeouts, "Timeouts (7 days)"], [st.suppressed_24h, "Suppressed requests (24 h)"], [st.rejected_24h, "Unknown hosts (24 h)"],
  ].map(([v, l]) => `<div class="stat"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`).join("");

  $("#servers").innerHTML = d.servers.map(serverCard).join("");
  $$("#servers [data-wake]").forEach((b) => b.addEventListener("click", () => wakeService(b.dataset.wake, b)));

  const tr = st.top_triggers_7d;
  $("#triggers").innerHTML = tr.length
    ? `<thead><tr><th>Wakes</th><th>Service</th><th>Path</th><th>User-Agent</th><th></th></tr></thead><tbody>` +
      tr.map((t) => `<tr><td>${t.count}</td><td>${esc(t.service)}</td><td class="mono">${esc(t.path || "–")}</td>
        <td class="mono">${esc(t.user_agent || "–")}</td><td>${ignoreButtons(t.path, t.user_agent)}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">No wakes recorded yet.</td></tr></tbody>`;
  bindIgnoreButtons($("#triggers"));
}

function serverCard(s) {
  let badge;
  if (s.waiting > 0) badge = `<span class="badge waking">Waking…</span>`;
  else if (s.awake) badge = `<span class="badge up">Awake</span>`;
  else badge = `<span class="badge down">Asleep</span>`;
  const lw = s.last_wake;
  let last = "never";
  if (lw) {
    const res = lw.status === "ok" ? `up after ${lw.wait_seconds}s` : lw.status === "timeout" ? `<span class="error">timeout</span>` : "in progress";
    const by = lw.source === "request" ? `${esc(lw.host)}${esc(lw.path || "")}` : `${esc(lw.source)}`;
    last = `${ago(lw.ts)} · ${res}<br><span class="muted mono">${by}</span>`;
  }
  const rows = s.services.map((v) => `<tr>
      <td><b>${esc(v.name)}</b><div class="muted small">${esc(v.hosts.join(", ") || "no hostname")}</div></td>
      <td class="mono">${v.port}</td>
      <td>${v.reachable ? `<span class="badge up">up</span>` : `<span class="badge down">down</span>`}</td>
      <td><button class="small" data-wake="${esc(v.key)}" ${v.reachable ? "disabled" : ""}>Wake now</button></td>
    </tr>`).join("");
  return `<div class="card server-card">
    <div class="head"><div><div class="name">${esc(s.name)}</div><div class="muted mono">${esc(s.ip)} · ${esc(s.mac)}</div></div>${badge}</div>
    <dl class="meta"><dt>Last wake</dt><dd>${last}</dd>
      ${s.cooldown_left > 0 ? `<dt>Cooldown</dt><dd>${s.cooldown_left}s left (no new packets)</dd>` : ""}
      ${s.waiting > 0 ? `<dt>Waiting</dt><dd>${s.waiting} request(s) held</dd>` : ""}</dl>
    <table class="table"><tbody>${rows}</tbody></table></div>`;
}

async function wakeService(key, btn) {
  btn.disabled = true; btn.textContent = "Waking…";
  try { await api("wake/" + encodeURIComponent(key), { method: "POST" }); toast("Wake started"); }
  catch (err) { toast(err.message); }
  setTimeout(loadOverview, 800);
}

function ignoreButtons(path, ua) {
  const p = (path || "").split("?")[0];
  let out = "";
  if (p && p !== "/") out += `<button class="small ghost" data-ignore-path="${esc(p)}" title="Add path prefix to ignore rules">Ignore path</button> `;
  if (ua) out += `<button class="small ghost" data-ignore-ua="${esc(ua)}" title="Add User-Agent to ignore rules">Ignore UA</button>`;
  return out;
}

function bindIgnoreButtons(root) {
  $$("[data-ignore-path]", root).forEach((b) => b.addEventListener("click", () => addIgnore("path", b.dataset.ignorePath)));
  $$("[data-ignore-ua]", root).forEach((b) => b.addEventListener("click", () => {
    const value = prompt("Ignore requests whose User-Agent contains:", b.dataset.ignoreUa);
    if (value) addIgnore("user_agent", value);
  }));
}

async function addIgnore(type, value) {
  if (type === "path") {
    value = prompt("Ignore requests whose path starts with:", value);
    if (!value) return;
  }
  try { await api("ignore", { method: "POST", body: { type, value } }); toast("Ignore rule added and applied"); }
  catch (err) { toast(err.message); }
}

// ------------------------------------------------------------- history ----
async function loadHistory(reset) {
  if (reset) { histOldest = null; $("#history").innerHTML = ""; }
  const q = new URLSearchParams({ limit: 100 });
  if ($("#histKind").value) q.set("kind", $("#histKind").value);
  if ($("#histService").value) q.set("service", $("#histService").value);
  if (histOldest) q.set("before", histOldest);
  let d;
  try { d = await api("events?" + q); } catch (_) { return; }
  if (reset) {
    $("#history").innerHTML = `<thead><tr><th>Time</th><th>Event</th><th>Service</th><th>Request</th><th>Details</th><th></th></tr></thead><tbody></tbody>`;
    fillServiceFilter();
  }
  const body = $("#history tbody");
  if (!d.events.length && reset) body.innerHTML = `<tr><td colspan="6" class="muted">No events.</td></tr>`;
  body.insertAdjacentHTML("beforeend", d.events.map(eventRow).join(""));
  bindIgnoreButtons(body);
  if (d.events.length) histOldest = d.events[d.events.length - 1].id;
  $("#histMore").classList.toggle("hidden", d.events.length < 100);
}

function eventRow(e) {
  let ev, details = "";
  if (e.kind === "wake") {
    const cls = e.status === "ok" ? "up" : e.status === "timeout" ? "bad" : "waking";
    const txt = e.status === "ok" ? `woke in ${e.wait_seconds}s` : e.status === "timeout" ? `timeout after ${e.wait_seconds}s` : "waking";
    ev = `<span class="badge ${cls}">${txt}</span>`;
    details = `via ${esc(e.source)}${e.client ? " · client " + esc(e.client) : ""}${e.proxy ? " · proxy " + esc(e.proxy) : ""}`;
  } else if (e.kind === "suppressed") {
    ev = `<span class="badge down">suppressed${e.count > 1 ? " ×" + e.count : ""}</span>`;
    details = `rule: ${esc(e.reason)}${e.count > 1 ? " · last " + ago(e.last_ts) : ""}`;
  } else if (e.kind === "rejected") {
    ev = `<span class="badge bad">unknown host</span>`;
    details = e.proxy ? "from proxy " + esc(e.proxy) : "";
  } else {
    ev = `<span class="badge down">config</span>`;
    details = esc(e.reason);
  }
  const req = e.host || e.path ? `<div class="mono">${esc(e.host)}${esc(e.path || "")}</div><div class="muted small mono">${esc(e.user_agent || "")}</div>` : "";
  return `<tr><td title="${esc(fmtTime(e.ts))}">${fmtTime(e.ts)}</td><td>${ev}</td><td>${esc(e.service || "")}</td>
    <td>${req}</td><td class="small">${details}</td>
    <td>${e.kind === "wake" && e.source === "request" ? ignoreButtons(e.path, e.user_agent) : ""}</td></tr>`;
}

let servicesForFilter = [];
async function fillServiceFilter() {
  if (servicesForFilter.length) return;
  try {
    const d = await api("overview");
    servicesForFilter = d.servers.flatMap((s) => s.services.map((v) => [v.key, `${v.name} (${s.name})`]));
    $("#histService").insertAdjacentHTML("beforeend", servicesForFilter.map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join(""));
  } catch (_) { /* ignore */ }
}
$("#histKind").addEventListener("change", () => loadHistory(true));
$("#histService").addEventListener("change", () => loadHistory(true));
$("#histRefresh").addEventListener("click", () => loadHistory(true));
$("#histMore").addEventListener("click", () => loadHistory(false));

// ---------------------------------------------------------------- logs ----
const LEVELS = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };
async function pollLogs() {
  try {
    const d = await api("logs?after=" + logSeq);
    if (d.lines.length) {
      logSeq = d.lines[d.lines.length - 1].seq;
      logLines = logLines.concat(d.lines).slice(-3000);
      renderLogs();
    } else if (!logLines.length) renderLogs();
  } catch (_) { /* ignore */ }
}

function renderLogs() {
  const f = $("#logFilter").value.toLowerCase();
  const min = LEVELS[$("#logLevel").value] || 0;
  const el = $("#logs");
  const lines = logLines.filter((l) => (LEVELS[l.level] || 0) >= min && (!f || l.msg.toLowerCase().includes(f)));
  el.innerHTML = lines.length
    ? lines.map((l) => `<span class="t">${fmtClock(l.ts)}</span> <span class="${l.level}">${l.level.padEnd(7)} ${esc(l.msg)}</span>`).join("\n")
    : `<span class="t">No log lines yet.</span>`;
  if ($("#logFollow").checked) el.scrollTop = el.scrollHeight;
}
$("#logFilter").addEventListener("input", renderLogs);
$("#logLevel").addEventListener("change", renderLogs);
$("#logClear").addEventListener("click", () => { logLines = []; renderLogs(); });

// ------------------------------------------------------------ settings ----
async function loadSettings() {
  $("#saveError").textContent = "";
  let d;
  try { d = await api("config"); } catch (err) { $("#settingsNotice").innerHTML = `<div class="notice warn">${esc(err.message)}</div>`; return; }
  defaults = d.defaults || {};
  $("#configPath").textContent = d.path;
  const notes = [];
  if (!d.writable) notes.push(`<div class="notice warn">The config file is read-only – mount it without <code>:ro</code> to save changes here.</div>`);
  $("#settingsNotice").innerHTML = notes.join("");
  $("#saveBtn").disabled = !d.writable;
  renderConfig(d.config);
}

function renderConfig(cfg) {
  const holder = $("#serverForms");
  holder.innerHTML = "";
  Object.entries(cfg.servers || {}).forEach(([key, s]) => holder.appendChild(serverForm(key, s)));
  $("#ignorePaths").value = (cfg.forward_auth.ignore_wake_paths || []).join("\n");
  $("#ignoreUAs").value = (cfg.forward_auth.ignore_wake_user_agents || []).join("\n");
}

function serverForm(key, s) {
  const node = $("#serverTpl").content.firstElementChild.cloneNode(true);
  const set = (f, v) => { const i = $(`[data-f="${f}"]`, node); if (i) i.value = v ?? ""; };
  set("key", key); set("name", s.name); set("mac", s.mac); set("ip", s.ip);
  SERVER_FIELDS.forEach((f) => { set(f, s[f]); const i = $(`[data-f="${f}"]`, node); i.placeholder = defaults[f] ?? ""; });
  $(".server-title", node).textContent = s.name || key || "New server";
  $("[data-f=name]", node).addEventListener("input", (e) => { $(".server-title", node).textContent = e.target.value || "Server"; });
  const tbody = $(".services-table tbody", node);
  Object.entries(s.services || {}).forEach(([k, v]) => tbody.appendChild(serviceRow(k, v)));
  $(".add-service", node).addEventListener("click", () => tbody.appendChild(serviceRow("", { hosts: [] })));
  $(".remove-server", node).addEventListener("click", () => {
    if ($$(".server-form").length <= 1) { toast("At least one server is required"); return; }
    if (confirm("Remove this server and its services?")) node.remove();
  });
  return node;
}

function serviceRow(key, v) {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><input data-s="key" required pattern="[a-z0-9][a-z0-9_.\\-]*" value="${esc(key)}"></td>
    <td><input data-s="name" value="${esc(v.name || "")}"></td>
    <td><input data-s="port" type="number" min="1" max="65535" required value="${esc(v.port || "")}" style="width:90px"></td>
    <td><input data-s="hosts" value="${esc((v.hosts || []).join(", "))}" placeholder="jellyfin.example.com"></td>
    <td><button type="button" class="small ghost danger">Remove</button></td>`;
  $("button", tr).addEventListener("click", () => tr.remove());
  return tr;
}

function collectConfig() {
  const servers = {};
  $$(".server-form").forEach((node) => {
    const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
    const key = val("key").toLowerCase();
    if (servers[key]) throw new Error(`Server key "${key}" is used twice`);
    const s = { name: val("name") || key, mac: val("mac"), ip: val("ip") };
    SERVER_FIELDS.forEach((f) => {
      const v = val(f);
      if (v !== "") s[f] = NUMERIC.has(f) ? Number(v) : v;
    });
    s.services = {};
    $$(".services-table tbody tr", node).forEach((tr) => {
      const g = (f) => $(`[data-s="${f}"]`, tr).value.trim();
      const k = g("key").toLowerCase();
      if (!k) return;
      s.services[k] = { name: g("name") || k, port: Number(g("port")), hosts: g("hosts").split(/[\s,]+/).filter(Boolean) };
    });
    servers[key] = s;
  });
  const lines = (id) => $(id).value.split("\n").map((x) => x.trim()).filter(Boolean);
  return { servers, forward_auth: { ignore_wake_paths: lines("#ignorePaths"), ignore_wake_user_agents: lines("#ignoreUAs") } };
}

$("#addServer").addEventListener("click", () => {
  const n = $$(".server-form").length + 1;
  const node = serverForm("server" + n, { name: "", services: {} });
  $("#serverForms").appendChild(node);
  $(".services-table tbody", node).appendChild(serviceRow("", { hosts: [] }));
  node.scrollIntoView({ behavior: "smooth" });
});
$("#reloadConfig").addEventListener("click", loadSettings);

$("#settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#saveError").textContent = "";
  let cfg;
  try { cfg = collectConfig(); } catch (err) { $("#saveError").textContent = err.message; return; }
  $("#saveBtn").disabled = true;
  try {
    const d = await api("config", { method: "PUT", body: cfg });
    renderConfig(d.config);
    servicesForFilter = [];
    toast("Saved and applied – no restart needed");
  } catch (err) { $("#saveError").textContent = err.message; }
  $("#saveBtn").disabled = false;
});

// ---------------------------------------------------------------- start ----
(async () => {
  try {
    const d = await api("session");
    if (!d.enabled) { showLogin("The dashboard is disabled. Set DASHBOARD_PASSWORD to enable it."); $("#loginForm button").disabled = true; return; }
    d.authenticated ? showMain() : showLogin();
  } catch (err) {
    showLogin(err.message);
    $("#loginForm button").disabled = /disabled/i.test(err.message);
  }
})();
