"use strict";
// wake-on-demand dashboard – plain JS, no build step.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SERVER_FIELDS = ["broadcast", "wake_port", "wake_packets", "wake_packet_interval", "timeout", "check_interval", "wake_cooldown", "reachable_cache_seconds"];
const NUMERIC = new Set(SERVER_FIELDS.filter((f) => f !== "broadcast"));

// ---------------------------------------------------------------- i18n ----
// English text is the key; DE maps it to German. {name} are placeholders.
const DE = {
  // static page
  "Sign in to the dashboard.": "Am Dashboard anmelden.",
  "Password": "Passwort",
  "Sign in": "Anmelden",
  "Sign out": "Abmelden",
  "Signed out.": "Abgemeldet.",
  "Overview": "Übersicht",
  "History": "Verlauf",
  "Logs": "Logs",
  "Settings": "Einstellungen",
  "Auto": "Auto",
  "Light": "Hell",
  "Dark": "Dunkel",
  "Top wake triggers": "Häufigste Weck-Auslöser",
  "(last 7 days)": "(letzte 7 Tage)",
  "Requests that woke a server. Background polling from apps shows up here – ignore it with one click.":
    "Anfragen, die einen Server geweckt haben. Hintergrund-Abfragen von Apps tauchen hier auf – mit einem Klick ignorieren.",
  "All events": "Alle Ereignisse",
  "Wakes": "Wakes",
  "Suppressed": "Unterdrückt",
  "Rejected hosts": "Abgelehnte Hosts",
  "Config changes": "Config-Änderungen",
  "All services": "Alle Services",
  "Refresh": "Aktualisieren",
  "Load more": "Mehr laden",
  "Filter…": "Filtern…",
  "All levels": "Alle Level",
  "Info and above": "Info und höher",
  "Warnings and errors": "Warnungen und Fehler",
  "Follow": "Mitlaufen",
  "Clear view": "Ansicht leeren",
  "+ Add server": "+ Server hinzufügen",
  "Ignore rules": "Ignore-Regeln",
  "Requests matching these never wake a server. One per line.": "Passende Anfragen wecken nie einen Server. Eine Regel pro Zeile.",
  "Path prefixes": "Pfad-Präfixe",
  "User-Agent contains": "User-Agent enthält",
  "Discard changes": "Änderungen verwerfen",
  "Save & apply": "Speichern & übernehmen",
  "Server": "Server",
  "Remove server": "Server entfernen",
  "Key": "Schlüssel",
  "Name": "Name",
  "MAC address": "MAC-Adresse",
  "IP address": "IP-Adresse",
  "Advanced": "Erweitert",
  "Broadcast": "Broadcast",
  "Wake port": "Wake-Port",
  "Packets per wake": "Pakete pro Wake",
  "Packet interval (s)": "Paket-Abstand (s)",
  "Timeout (s)": "Timeout (s)",
  "Check interval (s)": "Prüf-Intervall (s)",
  "Wake cooldown (s)": "Wake-Cooldown (s)",
  "\"Is up\" cache (s)": "„Ist an“-Cache (s)",
  "Services": "Services",
  "Port": "Port",
  "Hostnames (comma separated)": "Hostnamen (kommagetrennt)",
  "+ Add service": "+ Service hinzufügen",
  "Remove": "Entfernen",
  // dynamic
  "Login required": "Anmeldung erforderlich",
  "Wrong password": "Falsches Passwort",
  "Too many attempts – try again in a few minutes.": "Zu viele Versuche – bitte in ein paar Minuten erneut versuchen.",
  "The dashboard is disabled. Set DASHBOARD_PASSWORD to enable it.": "Das Dashboard ist deaktiviert. Setze DASHBOARD_PASSWORD, um es zu aktivieren.",
  "{n}s ago": "vor {n} s",
  "{n} min ago": "vor {n} Min.",
  "{n} h ago": "vor {n} Std.",
  "{n} d ago": "vor {n} Tagen",
  "Wake history is kept in memory only (data folder not writable) and is lost on restart. Mount the config folder writable – see README.":
    "Der Wake-Verlauf liegt nur im Speicher (Datenordner nicht beschreibbar) und geht beim Neustart verloren. Mounte /data beschreibbar – siehe README.",
  "The config file is read-only, so settings can't be saved from here. Mount it without <code>:ro</code>.":
    "Die Config-Datei ist schreibgeschützt, Einstellungen können hier nicht gespeichert werden. Mounte sie ohne <code>:ro</code>.",
  "The config file is read-only – mount it without <code>:ro</code> to save changes here.":
    "Die Config-Datei ist schreibgeschützt – mounte sie ohne <code>:ro</code>, um hier zu speichern.",
  "Wakes (24 h)": "Wakes (24 Std.)",
  "Wakes (7 days)": "Wakes (7 Tage)",
  "Avg. boot time (7 days)": "Ø Bootzeit (7 Tage)",
  "Timeouts (7 days)": "Timeouts (7 Tage)",
  "Suppressed requests (24 h)": "Unterdrückte Anfragen (24 Std.)",
  "Unknown hosts (24 h)": "Unbekannte Hosts (24 Std.)",
  "Service": "Service",
  "Path": "Pfad",
  "User-Agent": "User-Agent",
  "No wakes recorded yet.": "Noch keine Wakes aufgezeichnet.",
  "Waking…": "Wird geweckt…",
  "Awake": "Wach",
  "Asleep": "Schläft",
  "never": "nie",
  "up after {n}s": "an nach {n} s",
  "timeout": "Timeout",
  "in progress": "läuft",
  "no hostname": "kein Hostname",
  "up": "an",
  "down": "aus",
  "Wake now": "Jetzt wecken",
  "Last wake": "Letzter Wake",
  "Cooldown": "Cooldown",
  "{n}s left (no new packets)": "noch {n} s (keine neuen Pakete)",
  "Waiting": "Wartend",
  "{n} request(s) held": "{n} Anfrage(n) gehalten",
  "Wake started": "Wake gestartet",
  "Ignore path": "Pfad ignorieren",
  "Ignore UA": "UA ignorieren",
  "Add path prefix to ignore rules": "Pfad-Präfix zu den Ignore-Regeln hinzufügen",
  "Add User-Agent to ignore rules": "User-Agent zu den Ignore-Regeln hinzufügen",
  "Ignore requests whose User-Agent contains:": "Anfragen ignorieren, deren User-Agent enthält:",
  "Ignore requests whose path starts with:": "Anfragen ignorieren, deren Pfad beginnt mit:",
  "Ignore rule added and applied": "Ignore-Regel hinzugefügt und übernommen",
  "Time": "Zeit",
  "Event": "Ereignis",
  "Request": "Anfrage",
  "Details": "Details",
  "No events.": "Keine Ereignisse.",
  "woke in {n}s": "geweckt in {n} s",
  "timeout after {n}s": "Timeout nach {n} s",
  "waking": "weckt",
  "via {source}": "über {source}",
  "client {ip}": "Client {ip}",
  "proxy {ip}": "Proxy {ip}",
  "suppressed": "unterdrückt",
  "rule: {rule}": "Regel: {rule}",
  "last {ago}": "zuletzt {ago}",
  "unknown host": "unbekannter Host",
  "from proxy {ip}": "von Proxy {ip}",
  "config": "Config",
  "request": "Anfrage",
  "dashboard": "Dashboard",
  "check": "check",
  "No log lines yet.": "Noch keine Log-Zeilen.",
  "New server": "Neuer Server",
  "At least one server is required": "Mindestens ein Server ist nötig",
  "Remove this server and its services?": "Diesen Server samt Services entfernen?",
  "Server key \"{key}\" is used twice": "Server-Schlüssel „{key}“ ist doppelt vergeben",
  "Saved and applied – no restart needed": "Gespeichert und übernommen – kein Neustart nötig",
  // QoL additions
  "Form": "Formular",
  "YAML": "YAML",
  "Show a waiting page to browsers while a server wakes": "Browsern beim Aufwecken eine Warteseite zeigen",
  "Browsers get a page that reloads itself until the service is up, instead of a blank page that loads for minutes. Apps keep the old behaviour (the request is held).":
    "Browser bekommen eine Seite, die sich selbst neu lädt, bis der Service da ist – statt einer leeren Seite, die minutenlang lädt. Apps behalten das bisherige Verhalten (die Anfrage wird gehalten).",
  "Proxy names": "Proxy-Namen",
  "Name the reverse proxies that ask wake-on-demand, so the history shows where a request came from. One per line:":
    "Benenne die Reverse Proxys, die wake-on-demand fragen – dann zeigt der Verlauf, woher eine Anfrage kam. Eine pro Zeile:",
  "Notifications": "Benachrichtigungen",
  "Wake started": "Wake gestartet",
  "Server is up": "Server ist wach",
  "Server did not wake": "Server ist nicht aufgewacht",
  "Unknown host": "Unbekannter Host",
  "Language": "Sprache",
  "Type": "Typ",
  "URL": "URL",
  "Token (optional)": "Token (optional)",
  "ntfy: topic URL, e.g. https://ntfy.sh/my-topic · Gotify: server URL + app token · Discord: webhook URL · Webhook: any URL that accepts JSON (e.g. a Home Assistant webhook).":
    "ntfy: Topic-URL, z. B. https://ntfy.sh/mein-topic · Gotify: Server-URL + App-Token · Discord: Webhook-URL · Webhook: jede URL, die JSON annimmt (z. B. ein Home-Assistant-Webhook).",
  "+ Add target": "+ Ziel hinzufügen",
  "Send test notification": "Test-Benachrichtigung senden",
  "Sending…": "Sende…",
  "Test notification sent": "Test-Benachrichtigung gesendet",
  "failed": "fehlgeschlagen",
  "Test": "Testen",
  "Sends one magic packet and checks the service ports": "Sendet ein Magic Packet und prüft die Service-Ports",
  "Testing…": "Teste…",
  "Magic packet sent.": "Magic Packet gesendet.",
  "Packet error: {e}": "Paket-Fehler: {e}",
  "No services to check.": "Keine Services zum Prüfen.",
  "Quiet hours": "Ruhezeiten",
  "No automatic wakes in this time window (server time). \"Wake now\" in the dashboard still works.":
    "In diesem Zeitfenster keine automatischen Wakes (Serverzeit). „Jetzt wecken“ im Dashboard geht trotzdem.",
  "Quiet hours active": "Ruhezeit aktiv",
  "The config file as it is on disk, comments included. Saving validates it first. The API token is masked.":
    "Die Config-Datei wie sie auf der Platte liegt, inklusive Kommentaren. Beim Speichern wird sie zuerst geprüft. Der API-Token ist maskiert.",
  "Export": "Exportieren",
  "Import": "Importieren",
  "Imported – check and save": "Importiert – prüfen und speichern",
  "quiet hours": "Ruhezeit",
};

let lang = localStorage.getItem("wod-lang") || ((navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en");
let theme = localStorage.getItem("wod-theme") || "auto";

function t(key, params = {}) {
  let s = (lang === "de" && DE[key]) || key;
  for (const [k, v] of Object.entries(params)) s = s.replaceAll("{" + k + "}", v);
  return s;
}

// Translates static text, placeholders and titles; [data-dyn] parts are rendered by JS.
const origText = new WeakMap();
const ATTRS = ["placeholder", "title", "aria-label"];
function translateTree(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    if (!el || el.closest("script, style, [data-dyn]")) continue;
    if (!origText.has(n)) origText.set(n, n.nodeValue);
    const o = origText.get(n), k = o.trim();
    if (k) n.nodeValue = o.replace(k, t(k));
  }
  const els = root.querySelectorAll ? [root, ...root.querySelectorAll("*")] : [];
  els.forEach((el) => {
    if (!el.getAttribute || el.closest("[data-dyn]")) return;
    ATTRS.forEach((a) => {
      if (!el.hasAttribute(a)) return;
      const key = "i18n" + a.replace(/-./g, (m) => m[1].toUpperCase());
      if (!(key in el.dataset)) el.dataset[key] = el.getAttribute(a);
      el.setAttribute(a, t(el.dataset[key]));
    });
  });
}

function applyTheme() {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function applyPrefs() {
  document.documentElement.lang = lang;
  $$(".lang-select").forEach((s) => { s.value = lang; });
  $$(".theme-select").forEach((s) => { s.value = theme; });
  translateTree(document.body);
}

$$(".lang-select").forEach((s) => s.addEventListener("change", () => {
  lang = s.value;
  localStorage.setItem("wod-lang", lang);
  applyPrefs();
  servicesForFilter = [];
  $("#histService").innerHTML = `<option value="">${esc(t("All services"))}</option>`;
  if (!$("#main").classList.contains("hidden")) switchTab(currentTab);
  else if (!$("#loginHint").dataset.custom) $("#loginHint").textContent = t("Sign in to the dashboard.");
}));
$$(".theme-select").forEach((s) => s.addEventListener("change", () => {
  theme = s.value;
  localStorage.setItem("wod-theme", theme);
  applyTheme();
  $$(".theme-select").forEach((o) => { o.value = theme; });
}));

// ---------------------------------------------------------------- state ----
let currentTab = "overview";
let overviewTimer = null;
let logTimer = null;
let logSeq = 0;
let logLines = [];
let histOldest = null;
let defaults = {};
let servicesForFilter = [];

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: { "X-Requested-With": "wake-dashboard" }, credentials: "same-origin" };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch("api/" + path, init);
  let data = {};
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (res.status === 401 && path !== "login") { showLogin(); throw new Error(t("Login required")); }
  if (!res.ok || data.ok === false) throw new Error(t(data.error || res.statusText));
  return data;
}

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast"; el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

function ago(ts) {
  if (!ts) return "–";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return t("{n}s ago", { n: Math.round(s) });
  if (s < 3600) return t("{n} min ago", { n: Math.round(s / 60) });
  if (s < 86400) return t("{n} h ago", { n: Math.round(s / 3600) });
  return t("{n} d ago", { n: Math.round(s / 86400) });
}
const locale = () => (lang === "de" ? "de-DE" : undefined);
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString(locale());
const fmtClock = (ts) => new Date(ts * 1000).toLocaleTimeString(locale());

// ---------------------------------------------------------------- auth ----
function showLogin(hint) {
  stopTimers();
  $("#main").classList.add("hidden");
  $("#login").classList.remove("hidden");
  $("#loginHint").textContent = hint || t("Sign in to the dashboard.");
  if (hint) $("#loginHint").dataset.custom = "1"; else delete $("#loginHint").dataset.custom;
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
  showLogin(t("Signed out."));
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
  if (tab === "logs") { renderLogs(); pollLogs(); logTimer = setInterval(pollLogs, 2000); }
  if (tab === "settings") setSettingsMode(settingsMode);
}
$$("nav button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// ------------------------------------------------------------ overview ----
async function loadOverview() {
  let d;
  try { d = await api("overview"); } catch (_) { return; }
  const notices = [];
  if (!d.history_persistent) notices.push(t("Wake history is kept in memory only (data folder not writable) and is lost on restart. Mount the config folder writable – see README."));
  if (!d.config_writable) notices.push(t("The config file is read-only, so settings can't be saved from here. Mount it without <code>:ro</code>."));
  $("#notices").innerHTML = notices.map((n) => `<div class="notice warn">${n}</div>`).join("");

  const st = d.stats;
  let wakes24 = 0, wakes7 = 0, timeouts = 0;
  const boots = [];
  Object.values(st.servers).forEach((s) => {
    wakes24 += s.wakes_24h || 0; wakes7 += s.wakes_7d || 0; timeouts += s.timeouts_7d || 0;
    if (s.avg_boot_7d) boots.push(s.avg_boot_7d);
  });
  const avgBoot = boots.length ? (boots.reduce((a, b) => a + b, 0) / boots.length).toFixed(1) + " s" : "–";
  $("#stats").innerHTML = [
    [wakes24, "Wakes (24 h)"], [wakes7, "Wakes (7 days)"], [avgBoot, "Avg. boot time (7 days)"],
    [timeouts, "Timeouts (7 days)"], [st.suppressed_24h, "Suppressed requests (24 h)"], [st.rejected_24h, "Unknown hosts (24 h)"],
  ].map(([v, l]) => `<div class="stat"><div class="v">${esc(v)}</div><div class="l">${esc(t(l))}</div></div>`).join("");

  $("#servers").innerHTML = d.servers.map(serverCard).join("");
  $$("#servers [data-wake]").forEach((b) => b.addEventListener("click", () => wakeService(b.dataset.wake, b)));

  const tr = st.top_triggers_7d;
  $("#triggers").innerHTML = tr.length
    ? `<thead><tr><th>${t("Wakes")}</th><th>${t("Service")}</th><th>${t("Path")}</th><th>${t("User-Agent")}</th><th></th></tr></thead><tbody>` +
      tr.map((x) => `<tr><td>${x.count}</td><td>${esc(x.service)}</td><td class="mono">${esc(x.path || "–")}</td>
        <td class="mono">${esc(x.user_agent || "–")}</td><td>${ignoreButtons(x.path, x.user_agent)}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">${t("No wakes recorded yet.")}</td></tr></tbody>`;
  bindIgnoreButtons($("#triggers"));
}

function serverCard(s) {
  let badge;
  if (s.waiting > 0) badge = `<span class="badge waking">${t("Waking…")}</span>`;
  else if (!s.awake && s.in_quiet_hours) badge = `<span class="badge quiet">${t("Quiet hours active")}</span>`;
  else if (s.awake) badge = `<span class="badge up">${t("Awake")}</span>`;
  else badge = `<span class="badge down">${t("Asleep")}</span>`;
  const lw = s.last_wake;
  let last = t("never");
  if (lw) {
    const res = lw.status === "ok" ? t("up after {n}s", { n: lw.wait_seconds })
      : lw.status === "timeout" ? `<span class="error">${t("timeout")}</span>` : t("in progress");
    const by = lw.source === "request" ? `${esc(lw.host)}${esc(lw.path || "")}` : esc(t(lw.source));
    last = `${ago(lw.ts)} · ${res}<br><span class="muted mono">${by}</span>`;
  }
  const rows = s.services.map((v) => `<tr>
      <td><b>${esc(v.name)}</b><div class="muted small">${esc(v.hosts.join(", ") || t("no hostname"))}</div></td>
      <td class="mono">${v.port}</td>
      <td>${v.reachable ? `<span class="badge up">${t("up")}</span>` : `<span class="badge down">${t("down")}</span>`}</td>
      <td><button class="small" data-wake="${esc(v.key)}" ${v.reachable ? "disabled" : ""}>${t("Wake now")}</button></td>
    </tr>`).join("");
  return `<div class="card server-card">
    <div class="head"><div><div class="name">${esc(s.name)}</div><div class="muted mono">${esc(s.ip)} · ${esc(s.mac)}</div></div>${badge}</div>
    <dl class="meta"><dt>${t("Last wake")}</dt><dd>${last}</dd>
      ${s.quiet_hours ? `<dt>${t("Quiet hours")}</dt><dd>${esc(s.quiet_hours)}</dd>` : ""}
      ${s.cooldown_left > 0 ? `<dt>${t("Cooldown")}</dt><dd>${t("{n}s left (no new packets)", { n: s.cooldown_left })}</dd>` : ""}
      ${s.waiting > 0 ? `<dt>${t("Waiting")}</dt><dd>${t("{n} request(s) held", { n: s.waiting })}</dd>` : ""}</dl>
    <table class="table"><tbody>${rows}</tbody></table></div>`;
}

async function wakeService(key, btn) {
  btn.disabled = true; btn.textContent = t("Waking…");
  try { await api("wake/" + encodeURIComponent(key), { method: "POST" }); toast(t("Wake started")); }
  catch (err) { toast(err.message); }
  setTimeout(loadOverview, 800);
}

function ignoreButtons(path, ua) {
  const p = (path || "").split("?")[0];
  let out = "";
  if (p && p !== "/") out += `<button class="small ghost" data-ignore-path="${esc(p)}" title="${esc(t("Add path prefix to ignore rules"))}">${t("Ignore path")}</button> `;
  if (ua) out += `<button class="small ghost" data-ignore-ua="${esc(ua)}" title="${esc(t("Add User-Agent to ignore rules"))}">${t("Ignore UA")}</button>`;
  return out;
}

function bindIgnoreButtons(root) {
  $$("[data-ignore-path]", root).forEach((b) => b.addEventListener("click", () => addIgnore("path", b.dataset.ignorePath)));
  $$("[data-ignore-ua]", root).forEach((b) => b.addEventListener("click", () => addIgnore("user_agent", b.dataset.ignoreUa)));
}

async function addIgnore(type, value) {
  value = prompt(t(type === "path" ? "Ignore requests whose path starts with:" : "Ignore requests whose User-Agent contains:"), value);
  if (!value) return;
  try { await api("ignore", { method: "POST", body: { type, value } }); toast(t("Ignore rule added and applied")); }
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
    $("#history").innerHTML = `<thead><tr><th>${t("Time")}</th><th>${t("Event")}</th><th>${t("Service")}</th><th>${t("Request")}</th><th>${t("Details")}</th><th></th></tr></thead><tbody></tbody>`;
    fillServiceFilter();
  }
  const body = $("#history tbody");
  if (!d.events.length && reset) body.innerHTML = `<tr><td colspan="6" class="muted">${t("No events.")}</td></tr>`;
  body.insertAdjacentHTML("beforeend", d.events.map(eventRow).join(""));
  bindIgnoreButtons(body);
  if (d.events.length) histOldest = d.events[d.events.length - 1].id;
  $("#histMore").classList.toggle("hidden", d.events.length < 100);
}

function eventRow(e) {
  let ev;
  const details = [];
  if (e.kind === "wake") {
    const cls = e.status === "ok" ? "up" : e.status === "timeout" ? "bad" : "waking";
    const txt = e.status === "ok" ? t("woke in {n}s", { n: e.wait_seconds })
      : e.status === "timeout" ? t("timeout after {n}s", { n: e.wait_seconds }) : t("waking");
    ev = `<span class="badge ${cls}">${esc(txt)}</span>`;
    details.push(t("via {source}", { source: esc(t(e.source)) }));
    if (e.client) details.push(t("client {ip}", { ip: esc(e.client) }));
    if (e.proxy) details.push(t("proxy {ip}", { ip: esc(e.proxy_name || e.proxy) }));
  } else if (e.kind === "suppressed") {
    ev = `<span class="badge down">${t("suppressed")}${e.count > 1 ? " ×" + e.count : ""}</span>`;
    details.push(t("rule: {rule}", { rule: esc(t(e.reason)) }));
    if (e.count > 1) details.push(t("last {ago}", { ago: ago(e.last_ts) }));
  } else if (e.kind === "rejected") {
    ev = `<span class="badge bad">${t("unknown host")}</span>`;
    if (e.proxy) details.push(t("from proxy {ip}", { ip: esc(e.proxy_name || e.proxy) }));
  } else {
    ev = `<span class="badge down">${t("config")}</span>`;
    details.push(esc(e.reason));
  }
  const req = e.host || e.path ? `<div class="mono">${esc(e.host)}${esc(e.path || "")}</div><div class="muted small mono">${esc(e.user_agent || "")}</div>` : "";
  return `<tr><td>${fmtTime(e.ts)}</td><td>${ev}</td><td>${esc(e.service || "")}</td>
    <td>${req}</td><td class="small">${details.join(" · ")}</td>
    <td>${e.kind === "wake" && e.source === "request" ? ignoreButtons(e.path, e.user_agent) : ""}</td></tr>`;
}

async function fillServiceFilter() {
  if (servicesForFilter.length) return;
  try {
    const d = await api("overview");
    servicesForFilter = d.servers.flatMap((s) => s.services.map((v) => [v.key, `${v.name} (${s.name})`]));
    const sel = $("#histService"), cur = sel.value;
    sel.innerHTML = `<option value="">${esc(t("All services"))}</option>` +
      servicesForFilter.map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join("");
    sel.value = cur;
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
    }
  } catch (_) { /* ignore */ }
}

function renderLogs() {
  const f = $("#logFilter").value.toLowerCase();
  const min = LEVELS[$("#logLevel").value] || 0;
  const el = $("#logs");
  const lines = logLines.filter((l) => (LEVELS[l.level] || 0) >= min && (!f || l.msg.toLowerCase().includes(f)));
  el.innerHTML = lines.length
    ? lines.map((l) => `<span class="t">${fmtClock(l.ts)}</span> <span class="${l.level}">${l.level.padEnd(7)} ${esc(l.msg)}</span>`).join("\n")
    : `<span class="t">${t("No log lines yet.")}</span>`;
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
  $("#settingsNotice").innerHTML = d.writable ? ""
    : `<div class="notice warn">${t("The config file is read-only – mount it without <code>:ro</code> to save changes here.")}</div>`;
  $("#saveBtn").disabled = !d.writable;
  renderConfig(d.config);
}

function renderConfig(cfg) {
  const holder = $("#serverForms");
  holder.innerHTML = "";
  Object.entries(cfg.servers || {}).forEach(([key, s]) => holder.appendChild(serverForm(key, s)));
  $("#ignorePaths").value = (cfg.forward_auth.ignore_wake_paths || []).join("\n");
  $("#ignoreUAs").value = (cfg.forward_auth.ignore_wake_user_agents || []).join("\n");
  $("#waitingPage").checked = cfg.forward_auth.waiting_page !== false;
  $("#proxies").value = Object.entries(cfg.proxies || {}).map(([ip, name]) => `${ip} = ${name}`).join("\n");
  const n = cfg.notifications || {};
  $$("[data-n]").forEach((c) => { c.checked = !!n[c.dataset.n]; });
  $("#notifyLang").value = (n.targets || []).length ? (n.language || "en") : lang;
  $("#targets").innerHTML = "";
  (n.targets || []).forEach((tg) => $("#targets").appendChild(targetRow(tg)));
  $("#notifyResult").textContent = "";
}

function targetRow(tg = {}) {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><select data-t="type">${["ntfy", "gotify", "discord", "webhook"].map((x) =>
      `<option value="${x}" ${tg.type === x ? "selected" : ""}>${x}</option>`).join("")}</select></td>
    <td><input data-t="url" value="${esc(tg.url || "")}" placeholder="https://ntfy.sh/my-topic"></td>
    <td><input data-t="token" value="${esc(tg.token || "")}" autocomplete="off"></td>
    <td><button type="button" class="small ghost danger">${t("Remove")}</button></td>`;
  $("button", tr).addEventListener("click", () => tr.remove());
  return tr;
}

function collectNotifications() {
  const n = { language: $("#notifyLang").value, targets: [] };
  $$("[data-n]").forEach((c) => { n[c.dataset.n] = c.checked; });
  $$("#targets tr").forEach((tr) => {
    const g = (f) => $(`[data-t="${f}"]`, tr).value.trim();
    if (g("url")) n.targets.push({ type: g("type"), url: g("url"), token: g("token") });
  });
  return n;
}

function serverForm(key, s) {
  const node = $("#serverTpl").content.firstElementChild.cloneNode(true);
  translateTree(node);
  const set = (f, v) => { const i = $(`[data-f="${f}"]`, node); if (i) i.value = v ?? ""; };
  set("key", key); set("name", s.name); set("mac", s.mac); set("ip", s.ip); set("quiet_hours", s.quiet_hours);
  SERVER_FIELDS.forEach((f) => { set(f, s[f]); $(`[data-f="${f}"]`, node).placeholder = defaults[f] ?? ""; });
  const title = $(".server-title", node);
  title.dataset.dyn = "";
  title.textContent = s.name || key || t("New server");
  $("[data-f=name]", node).addEventListener("input", (e) => { title.textContent = e.target.value || t("Server"); });
  const tbody = $(".services-table tbody", node);
  Object.entries(s.services || {}).forEach(([k, v]) => tbody.appendChild(serviceRow(k, v)));
  $(".add-service", node).addEventListener("click", () => tbody.appendChild(serviceRow("", { hosts: [] })));
  $(".test-server", node).addEventListener("click", (e) => testServer(node, e.target));
  $(".remove-server", node).addEventListener("click", () => {
    if ($$(".server-form").length <= 1) { toast(t("At least one server is required")); return; }
    if (confirm(t("Remove this server and its services?"))) node.remove();
  });
  return node;
}

function serviceRow(key, v) {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><input data-s="key" required pattern="[a-z0-9][a-z0-9_.\\-]*" value="${esc(key)}"></td>
    <td><input data-s="name" value="${esc(v.name || "")}"></td>
    <td><input data-s="port" type="number" min="1" max="65535" required value="${esc(v.port || "")}" style="width:90px"></td>
    <td><input data-s="hosts" value="${esc((v.hosts || []).join(", "))}" placeholder="jellyfin.example.com"></td>
    <td><button type="button" class="small ghost danger">${t("Remove")}</button></td>`;
  $("button", tr).addEventListener("click", () => tr.remove());
  return tr;
}

function collectConfig() {
  const servers = {};
  $$(".server-form").forEach((node) => {
    const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
    const key = val("key").toLowerCase();
    if (servers[key]) throw new Error(t("Server key \"{key}\" is used twice", { key }));
    const s = { name: val("name") || key, mac: val("mac"), ip: val("ip") };
    if (val("quiet_hours")) s.quiet_hours = val("quiet_hours");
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
  const proxies = {};
  lines("#proxies").forEach((l) => {
    const i = l.indexOf("=");
    if (i > 0) proxies[l.slice(0, i).trim()] = l.slice(i + 1).trim();
  });
  return {
    servers,
    forward_auth: { ignore_wake_paths: lines("#ignorePaths"), ignore_wake_user_agents: lines("#ignoreUAs"), waiting_page: $("#waitingPage").checked },
    proxies,
    notifications: collectNotifications(),
  };
}

function serverFromForm(node) {
  const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
  const s = { name: val("name"), mac: val("mac"), ip: val("ip"), services: {} };
  SERVER_FIELDS.forEach((f) => { const v = val(f); if (v !== "") s[f] = NUMERIC.has(f) ? Number(v) : v; });
  $$(".services-table tbody tr", node).forEach((tr) => {
    const g = (f) => $(`[data-s="${f}"]`, tr).value.trim();
    if (g("key") && g("port")) s.services[g("key").toLowerCase()] = { name: g("name"), port: Number(g("port")) };
  });
  return s;
}

async function testServer(node, btn) {
  const out = $(".test-result", node);
  btn.disabled = true; out.textContent = t("Testing…");
  try {
    const d = await api("test/server", { method: "POST", body: { server: serverFromForm(node) } });
    const parts = [d.packet === "sent" ? `<span class="ok-text">${t("Magic packet sent.")}</span>` : `<span class="error">${esc(t("Packet error: {e}", { e: d.packet }))}</span>`];
    parts.push(d.services.length
      ? d.services.map((v) => `${esc(v.key)}:${v.port} ${v.reachable ? `<span class="badge up">${t("up")}</span>` : `<span class="badge down">${t("down")}</span>`}`).join(" &nbsp; ")
      : t("No services to check."));
    out.innerHTML = parts.join("<br>");
  } catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  btn.disabled = false;
}

$("#addTarget").addEventListener("click", () => $("#targets").appendChild(targetRow({ type: "ntfy" })));
$("#testNotify").addEventListener("click", async (e) => {
  const out = $("#notifyResult");
  e.target.disabled = true; out.textContent = t("Sending…");
  try {
    const d = await api("test/notify", { method: "POST", body: { notifications: collectNotifications() } });
    out.innerHTML = `<span class="ok-text">${t("Test notification sent")}</span>`;
    void d;
  } catch (err) {
    out.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
  e.target.disabled = false;
});

// YAML view
let settingsMode = "form";
function setSettingsMode(mode) {
  settingsMode = mode;
  $$(".segmented button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("#settingsForm").classList.toggle("hidden", mode !== "form");
  $("#yamlView").classList.toggle("hidden", mode !== "yaml");
  mode === "yaml" ? loadYaml() : loadSettings();
}
$$(".segmented button").forEach((b) => b.addEventListener("click", () => setSettingsMode(b.dataset.mode)));

async function loadYaml() {
  $("#yamlError").textContent = "";
  try {
    const d = await api("config/raw");
    $("#yamlText").value = d.yaml;
    $("#saveYaml").disabled = !d.writable;
  } catch (err) { $("#yamlError").textContent = err.message; }
}
$("#reloadYaml").addEventListener("click", loadYaml);
$("#saveYaml").addEventListener("click", async () => {
  $("#yamlError").textContent = "";
  try {
    await api("config/raw", { method: "PUT", body: { yaml: $("#yamlText").value } });
    toast(t("Saved and applied – no restart needed"));
    servicesForFilter = [];
    loadYaml();
  } catch (err) { $("#yamlError").textContent = err.message; }
});
$("#exportYaml").addEventListener("click", () => {
  const blob = new Blob([$("#yamlText").value], { type: "text/yaml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `wake-on-demand-config-${new Date().toISOString().slice(0, 10)}.yaml`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$("#importYaml").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  $("#yamlText").value = await file.text();
  e.target.value = "";
  toast(t("Imported – check and save"));
});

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
    toast(t("Saved and applied – no restart needed"));
  } catch (err) { $("#saveError").textContent = err.message; }
  $("#saveBtn").disabled = false;
});

// ---------------------------------------------------------------- start ----
applyTheme();
applyPrefs();
(async () => {
  try {
    const d = await api("session");
    if (!d.enabled) throw new Error("Dashboard disabled");
    d.authenticated ? showMain() : showLogin();
  } catch (err) {
    const disabled = /disabled/i.test(err.message);
    showLogin(disabled ? t("The dashboard is disabled. Set DASHBOARD_PASSWORD to enable it.") : err.message);
    $("#loginForm button").disabled = disabled;
  }
})();
