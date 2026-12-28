/* Wake on Demand card: one server at a glance, with wake and sleep, the last 24 hours, jobs and automation.
 *
 *   type: custom:wake-on-demand-card
 *   entity: sensor.big_status        # optional, any entity of the server's device (default: the first server)
 *   name: Big                        # optional
 *   view: full                       # optional: full | status | history | compact
 *   theme: auto                      # optional: auto (follows Home Assistant) | dark | light
 *   show_jobs: true                  # optional
 *   show_switches: true              # optional
 *
 * The integration loads this file itself; no resource needs to be added.
 */
const DOMAIN = 'wake_on_demand';
const VIEWS = ['full', 'status', 'history', 'compact'];
const THEMES = ['auto', 'dark', 'light'];
const FLAGS = ['auto_sleep', 'wake_schedule', 'quiet_hours'];
const KEEP_HOURS = [1, 2, 4, 8];
const HISTORY_EVERY = 5 * 60 * 1000;
const DAY = 24 * 3600 * 1000;
const DOCS = 'https://github.com/mikehr03/wake-on-demand/blob/main/docs';

const TEXT = {
  en: {
    asleep: 'Asleep', waking: 'Starting', awake: 'Awake', busy: 'Busy', offline: 'Not reachable',
    live: 'Wake on Demand, live', lastSeen: 'Last seen {0}', services: '{0} of {1} online',
    sinceAwake: 'awake {0}', sinceAsleep: 'asleep {0}', since: 'for {0}', sinceDay: 'for over 24 h', left: 's left', usually: 'usually {0}', booting: 'Starting for {0}',
    sleepsIn: 'Sleeps in {0}', autoSleep: 'Auto-sleep', heldUntil: 'Kept awake until {0}', heldForever: 'Kept awake until you end it',
    wake: 'Wake', sleep: 'Sleep', sure: 'Really sleep?', keep: 'Keep awake', keepFor: 'Keep awake for', end: 'End',
    energy: 'Energy today', lastWake: 'Last wake', bootTook: 'Started in {0}', ago: '{0} ago',
    nextWake: 'Next wake', scheduled: 'Scheduled', nextUse: 'Next use', likely: '{0} % likely', keptBy: 'Keeps it awake',
    disk: 'Disk problem', history: 'History', jobs: 'Jobs', switches: 'Automation', day: 'Last 24 hours', awakeFor: 'awake for {0}',
    yesterday: 'yesterday', half: '12 h ago', nowAxis: 'now', noData: 'No data yet', loading: 'Loading …',
    run: 'Run', cancel: 'Cancel', never: 'Never run', running: 'Running', ok: 'Done', error: 'Failed', cancelled: 'Cancelled', next: 'next {0}',
    auto_sleep: 'Auto-sleep', wake_schedule: 'Scheduled wake', quiet_hours: 'Quiet hours',
    auto_sleep_note: 'Sleeps when nobody uses it', wake_schedule_note: 'Wakes at the planned times', quiet_hours_note: 'No automatic wakes in these hours',
    none: 'No Wake on Demand server found', noneHint: 'Set up the integration first, then your servers appear here.', setup: 'Set up the integration',
    gone: 'This server no longer exists', goneHint: 'Edit the card and choose a server.', failed: 'Did not work: {0}',
    description: 'Wake, sleep and watch one server', sugFull: 'Full card', sugCompact: 'Compact',
    s: 's', min: 'min', h: 'h', d: 'd',
    edServer: 'Server', edView: 'View', edTheme: 'Colors', edName: 'Name', edShow: 'Show', full: 'Full', status: 'Status', compact: 'Compact',
    auto: 'Automatic', dark: 'Dark', light: 'Light', turnOn: 'Turn on', how: 'How it works',
    fWake: 'Status and waking found', fWakeSleep: 'Status, waking and sleeping found', fNoSleep: 'No sleep method set up yet',
    fPower: 'Power sensor found', fNoPower: 'No power sensor, so no power and costs', fAuto: 'Auto-sleep is on', fNoAuto: 'Auto-sleep is off',
    fJobs: '{0} jobs found', fJob: '1 job found',
  },
  de: {
    asleep: 'Schläft', waking: 'Startet', awake: 'Ist wach', busy: 'Beschäftigt', offline: 'Nicht erreichbar',
    live: 'Wake on Demand, live', lastSeen: 'Zuletzt {0}', services: '{0} von {1} online',
    sinceAwake: 'wach {0}', sinceAsleep: 'schläft {0}', since: 'seit {0}', sinceDay: 'seit über 24 Std', left: 's übrig', usually: 'meist {0}', booting: 'Startet seit {0}',
    sleepsIn: 'Schläft in {0}', autoSleep: 'Auto-Schlaf', heldUntil: 'Bleibt wach bis {0}', heldForever: 'Bleibt wach, bis du es beendest',
    wake: 'Wecken', sleep: 'Schlafen', sure: 'Wirklich schlafen?', keep: 'Wach halten', keepFor: 'Wach halten für', end: 'Beenden',
    energy: 'Strom heute', lastWake: 'Zuletzt geweckt', bootTook: 'Start in {0}', ago: 'vor {0}',
    nextWake: 'Nächstes Wecken', scheduled: 'Geplant', nextUse: 'Nächste Nutzung', likely: 'Zu {0} % erwartet', keptBy: 'Hält ihn wach',
    disk: 'Plattenproblem', history: 'Verlauf', jobs: 'Jobs', switches: 'Automatik', day: 'Letzte 24 Stunden', awakeFor: '{0} wach',
    yesterday: 'gestern', half: 'vor 12 Std', nowAxis: 'jetzt', noData: 'Noch keine Daten', loading: 'Lädt …',
    run: 'Starten', cancel: 'Abbrechen', never: 'Nie gelaufen', running: 'Läuft', ok: 'Fertig', error: 'Fehler', cancelled: 'Abgebrochen', next: 'nächster {0}',
    auto_sleep: 'Auto-Schlaf', wake_schedule: 'Geplantes Wecken', quiet_hours: 'Ruhezeiten',
    auto_sleep_note: 'Schläft, wenn ihn niemand nutzt', wake_schedule_note: 'Weckt zu den geplanten Zeiten', quiet_hours_note: 'Kein automatisches Wecken in dieser Zeit',
    none: 'Kein Wake-on-Demand-Server gefunden', noneHint: 'Richte zuerst die Integration ein, dann erscheinen deine Server hier.', setup: 'Integration einrichten',
    gone: 'Diesen Server gibt es nicht mehr', goneHint: 'Bearbeite die Karte und wähle einen Server.', failed: 'Hat nicht geklappt: {0}',
    description: 'Einen Server wecken, schlafen legen und im Blick behalten', sugFull: 'Volle Karte', sugCompact: 'Kompakt',
    s: 's', min: 'min', h: 'Std', d: 'Tagen',
    edServer: 'Server', edView: 'Ansicht', edTheme: 'Farben', edName: 'Name', edShow: 'Anzeigen', full: 'Voll', status: 'Status', compact: 'Kompakt',
    auto: 'Automatisch', dark: 'Dunkel', light: 'Hell', turnOn: 'Einschalten', how: 'So geht es',
    fWake: 'Status und Wecken gefunden', fWakeSleep: 'Status, Wecken und Schlafen gefunden', fNoSleep: 'Noch keine Schlafmethode eingerichtet',
    fPower: 'Stromsensor gefunden', fNoPower: 'Kein Stromsensor, daher kein Verbrauch und keine Kosten', fAuto: 'Auto-Schlaf ist eingeschaltet', fNoAuto: 'Auto-Schlaf ist ausgeschaltet',
    fJobs: '{0} Jobs gefunden', fJob: '1 Job gefunden',
  },
};

const COLORS = {
  dark: { card: '#141d1f', ink: '#ffffff', sub: '#aebbb9', acc: '#36e2c4', net: 'rgba(54,226,196,.22)', track: '#38444a', tile: '#1e292b',
    edge: '#2b383a', ok: '#8fe3a6', warn: '#ffc27a', bad: '#ff9a90', tab: '#33484a', onacc: '#0b1f1d', glow: '.34' },
  light: { card: '#ffffff', ink: '#10201e', sub: '#52625f', acc: '#0b7f76', net: 'rgba(11,127,118,.22)', track: '#d5dfdd', tile: '#f0f5f4',
    edge: '#dbe4e2', ok: '#1c7440', warn: '#8f5200', bad: '#b3261e', tab: '#ffffff', onacc: '#ffffff', glow: '.28' },
};
// light strip of the drawn server: top edge, left, right
const LIGHTS = {
  asleep: ['#7d8b90', '#5d6a6f', '#465156', 0], offline: ['#7d8b90', '#5d6a6f', '#465156', 0], waking: ['#ffd9a0', '#ff9a2e', '#cf6f0c', 1],
  awake: ['#d6f7a6', '#84ee2f', '#55b80b', 1], busy: ['#b5fbee', '#36e2c4', '#149c87', 1],
};
const BANDS = { asleep: 'var(--track)', waking: '#ff9a2e', awake: '#6fce3a', busy: '#22b9a0' };

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const usable = (s) => !!s && s.state !== 'unavailable' && s.state !== 'unknown' && s.state !== '';
const num = (s) => (usable(s) && isFinite(Number(s.state)) ? Number(s.state) : null);
const time = (s) => { const t = usable(s) ? Date.parse(s.state) : NaN; return isNaN(t) ? null : t; };
const language = (hass) => hass?.locale?.language || hass?.language || 'en';

function translate(hass, key, ...args) {
  const lang = language(hass).slice(0, 2);
  const text = (TEXT[lang] || TEXT.en)[key] ?? TEXT.en[key] ?? key;
  return args.reduce((t, a, i) => t.replace(`{${i}}`, a), text);
}

// the status sensor of every server, sorted by name
function servers(hass) {
  return Object.values(hass?.entities || {})
    .filter((e) => e.platform === DOMAIN && e.translation_key === 'status' && e.device_id)
    .map((e) => ({ entity: e.entity_id, device: e.device_id, name: deviceName(hass, e.device_id) || e.entity_id }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

function deviceName(hass, id) {
  const d = hass?.devices?.[id];
  return d?.name_by_user || d?.name || '';
}

// the entities of one server, found by translation key, so renamed entities keep working
class Server {
  constructor(hass, entity) {
    this.hass = hass;
    this.device = entity ? hass.entities?.[entity]?.device_id : servers(hass)[0]?.device;
    this.entities = this.device ? Object.values(hass.entities).filter((e) => e.device_id === this.device && e.platform === DOMAIN) : [];
    this.name = deviceName(hass, this.device);
  }

  id(key, domain) {
    return this.entities.find((e) => e.translation_key === key && (!domain || e.entity_id.startsWith(`${domain}.`)))?.entity_id;
  }

  get(key, domain) {
    const id = this.id(key, domain);
    return id ? this.hass.states[id] : undefined;
  }

  get canSleep() { return !!this.id('sleep', 'button'); }

  get flags() {
    return FLAGS.filter((f) => this.id(f, 'switch') && (f !== 'auto_sleep' || this.canSleep));
  }

  get jobs() {
    const jobs = {};
    for (const e of this.entities) {
      const s = this.hass.states[e.entity_id];
      const job = s?.attributes?.job;
      if (!job) continue;
      jobs[job] = jobs[job] || {};
      if (e.translation_key === 'job_status') jobs[job].sensor = s;
      if (e.translation_key === 'job_run') jobs[job].run = e.entity_id;
      if (e.translation_key === 'job_cancel') jobs[job].cancel = e.entity_id;
    }
    return Object.values(jobs).filter((j) => j.sensor);
  }

  signature() {
    return `${this.name};` + this.entities.map((e) => {
      const s = this.hass.states[e.entity_id];
      return s ? `${e.entity_id}=${s.state}|${s.last_updated}` : e.entity_id;
    }).join(';');
  }
}

const LOGO = `<svg class="logo" viewBox="0 0 512 512" aria-hidden="true"><defs><linearGradient id="g" x1="0" y1=".2" x2="1" y2=".8"><stop stop-color="#22c5cf"/>
  <stop offset="1" stop-color="#4ff0b8"/></linearGradient></defs><rect width="512" height="512" fill="url(#g)"/><g transform="translate(256 270) scale(1.72)" fill="#0b1f1d">
  <path transform="rotate(14)" d="M60-80A100 100 0 1 1-60-80A82 82 0 1 0 60-80Z"/><rect x="-14" y="-112" width="28" height="106" rx="14"/></g></svg>`;

function drawServer(state, width, label, glow) {
  const [hi, mid, lo, shine] = LIGHTS[state] || LIGHTS.offline;
  const slab = (y, h) => `<path fill="#2c3a41" stroke="#2c3a41" d="M-56.3 ${y}L0 ${y + 32.5}V${y + 32.5 + h}L-56.3 ${y + h}Z"/>
    <path fill="#1c272d" stroke="#1c272d" d="M56.3 ${y}L0 ${y + 32.5}V${y + 32.5 + h}L56.3 ${y + h}Z"/>`;
  const bays = (y) => [0, 1, 2].map((i) => `<path d="M${-49 + i * 15} ${y + i * 8.7}l10 5.8" stroke="#4b5c64" stroke-width="4" stroke-linecap="round"/>`).join('');
  return `<svg class="server ${esc(state)}" viewBox="-80 -84 160 164" width="${width}" role="img" aria-label="${esc(label)}">
    <ellipse cy="0" rx="76" ry="62" fill="${mid}" opacity="${shine ? glow : 0}" style="filter:blur(16px)"/>
    <g stroke-linejoin="round" stroke-width="5">${slab(16, 25)}
      <g class="strip"><path fill="${mid}" stroke="${mid}" d="M-56.3 6L0 38.5V46L-56.3 13.5Z"/><path fill="${lo}" stroke="${lo}" d="M56.3 6L0 38.5V46L56.3 13.5Z"/></g>
      ${slab(-23, 25)}<path fill="#3d4f57" stroke="#3d4f57" d="M0-60.5L56.3-28L0 4.5L-56.3-28Z"/></g>
    ${bays(-9)}${bays(29)}<circle class="strip" cx="-9" cy="20" r="3.6" fill="${hi}"/><circle class="strip" cx="-9" cy="58" r="3.6" fill="${hi}"/></svg>`;
}

const ICONS = {
  power: 'M12 3.5v8M6.6 6.8a7.6 7.6 0 1 0 10.8 0', moon: 'M20 14.2A8.2 8.2 0 0 1 9.8 4a8.2 8.2 0 1 0 10.2 10.2Z',
  cup: 'M4 9h12v6a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4ZM16 10.5h1.5a2.5 2.5 0 0 1 0 5H16M8 3v2.5M12 3v2.5', warn: 'M12 8.5v5M12 17v.01M10.3 4.2 2.8 17.4A2 2 0 0 0 4.5 20.4h15a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0Z',
  check: 'M5 12.5l4.5 4.5L19 7.5', info: 'M12 7v6M12 17v.01',
};
const icon = (name, size = 20) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;

const CARD_CSS = `
  :host { display: block; }
  ha-card { box-sizing: border-box; container-type: inline-size; padding: 18px; border-radius: var(--ha-card-border-radius, 20px); border: 1px solid var(--edge);
    background: var(--card); color: var(--ink); box-shadow: none; line-height: 1.4; -webkit-font-smoothing: antialiased; overflow: hidden;
    font-family: "Hanken Grotesk", var(--ha-font-family-body, Roboto), system-ui, sans-serif; }
  ha-card.compact { padding: 12px 14px; }
  .stack { display: flex; flex-direction: column; gap: 16px; }
  .head { display: flex; align-items: center; gap: 12px; }
  .logo { width: 38px; height: 38px; flex: none; border-radius: 10px; }
  .grow { flex: 1; min-width: 0; }
  h2 { margin: 0; font-size: 18px; line-height: 1.2; font-weight: 700; letter-spacing: -.01em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  p { margin: 0; }
  .sub { font-size: 13px; color: var(--sub); }
  .services { font-size: 14px; font-weight: 600; white-space: nowrap; }
  .hero { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .verdict { font-size: 26px; line-height: 1.15; font-weight: 700; letter-spacing: -.02em; }
  .big { margin-top: 8px; font-size: 44px; line-height: 1; font-weight: 700; letter-spacing: -.035em; font-variant-numeric: tabular-nums; }
  .big small { font-size: 16px; font-weight: 500; letter-spacing: 0; color: var(--sub); }
  .server { display: block; flex: none; overflow: visible; }
  .waking .strip { animation: pulse 1.6s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: .45; } }
  .bar { height: 6px; border-radius: 3px; background: var(--track); overflow: hidden; }
  .bar span { display: block; height: 100%; border-radius: 3px; background: var(--fill, var(--acc)); transition: width 1s linear; }
  .under { display: flex; justify-content: space-between; gap: 12px; margin-top: 7px; font-size: 13px; color: var(--sub); }
  .under b { color: var(--ink); font-weight: 600; }
  button, a.btn { font: inherit; font-size: 15px; font-weight: 600; color: var(--ink); background: var(--tile); border: 0; border-radius: 12px; min-height: 46px;
    padding: 0 16px; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 8px; text-decoration: none; box-sizing: border-box; }
  button:hover, a.btn:hover { filter: brightness(1.08); }
  button:focus-visible, a.btn:focus-visible { outline: 2px solid var(--acc); outline-offset: 2px; }
  button[aria-busy] { opacity: .55; cursor: progress; }
  .primary { background: var(--acc) !important; color: var(--onacc) !important; }
  .sure { background: var(--warn) !important; color: var(--card) !important; }
  .actions { display: flex; gap: 10px; flex-wrap: wrap; }
  .actions > button { flex: 1 1 130px; }
  .pick { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .pick span { flex: 1 1 100%; }
  .pick button { flex: 1; min-height: 44px; padding: 0 8px; white-space: nowrap; }
  .tiles { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .tile { display: block; width: 100%; min-height: 0; text-align: left; border-radius: 14px; padding: 11px 13px; font-weight: 400; }
  .tiles .tile:last-child:nth-child(odd) { grid-column: 1 / -1; }
  .tile span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile .val { margin: 2px 0 1px; font-size: 20px; line-height: 1.25; font-weight: 700; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
  .tile .val.text { font-size: 15px; line-height: 25px; letter-spacing: 0; }
  .alert { display: flex; gap: 10px; align-items: flex-start; padding: 11px 13px; border-radius: 14px; background: var(--tile); color: var(--bad); font-size: 14px; }
  .alert svg { flex: none; }
  .alert b { display: block; }
  .alert span { color: var(--ink); overflow-wrap: anywhere; }
  .tabs { display: flex; gap: 4px; padding: 4px; border-radius: 15px; background: var(--tile); }
  .tabs button { flex: 1; min-height: 44px; padding: 0 6px; border-radius: 11px; font-size: 14px; background: transparent; color: var(--sub); }
  .tabs button[aria-pressed=true] { background: var(--tab); color: var(--ink); }
  .between { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
  .between b { font-size: 15px; }
  .chart { display: block; width: 100%; margin-top: 8px; font-family: inherit; }
  .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 4px; font-size: 13px; color: var(--sub); }
  .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; }
  .row { display: flex; align-items: center; gap: 12px; min-height: 48px; }
  .row + .row { border-top: 1px solid var(--edge); padding-top: 10px; margin-top: 10px; }
  .row b { font-size: 15px; font-weight: 600; display: block; }
  .row button { min-height: 44px; font-size: 14px; }
  .row .bar { margin-top: 6px; }
  .st-ok { color: var(--ok); } .st-error { color: var(--bad); } .st-running, .st-cancelled { color: var(--warn); }
  .toggle { width: 52px; min-height: 44px; padding: 0; background: none; flex: none; }
  .toggle i { width: 48px; height: 28px; border-radius: 14px; background: var(--track); position: relative; transition: background .15s; }
  .toggle i::after { content: ""; position: absolute; top: 3px; left: 3px; width: 22px; height: 22px; border-radius: 50%; background: #fff; transition: transform .15s; }
  .toggle[aria-checked=true] i { background: var(--acc); }
  .toggle[aria-checked=true] i::after { transform: translateX(20px); }
  .small { display: flex; align-items: center; gap: 14px; }
  .small h2 { font-size: 17px; line-height: 1.25; }
  .small .state { font-size: 14px; font-weight: 600; }
  .small > button { flex: none; padding: 0 14px; }
  .t-asleep, .t-offline { color: var(--sub); } .t-waking { color: var(--warn); } .t-awake { color: var(--ok); } .t-busy { color: var(--acc); }
  .fail { color: var(--bad); font-size: 13px; overflow-wrap: anywhere; }
  @container (max-width: 330px) { .services { display: none; } .big { font-size: 36px; } .tile .val { font-size: 17px; } .hero .server { width: 84px; } }
  @media (prefers-reduced-motion: reduce) { .waking .strip { animation: none; } .bar span, .toggle i, .toggle i::after { transition: none; } }
`;

class WakeOnDemandCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `<style>${CARD_CSS}</style><ha-card></ha-card>`;
    this._card = this.shadowRoot.querySelector('ha-card');
    this._card.addEventListener('click', (e) => this._click(e));
    this._ui = { tab: null, keep: false, sure: false, fail: '', wait: null };
  }

  static getConfigElement() { return document.createElement('wake-on-demand-card-editor'); }

  static getStubConfig(hass) {
    const first = servers(hass)[0];
    return first ? { entity: first.entity } : {};
  }

  setConfig(config) {
    if (!config) throw new Error('Invalid configuration');
    if (config.view && !VIEWS.includes(config.view)) throw new Error(`view must be one of: ${VIEWS.join(', ')}`);
    if (config.theme && !THEMES.includes(config.theme)) throw new Error(`theme must be one of: ${THEMES.join(', ')}`);
    if (config.entity !== this._config?.entity) { this._history = null; this._loaded = 0; }
    this._config = { view: 'full', theme: 'auto', show_jobs: true, show_switches: true, ...config };
    this._last = null;
    if (this._hass) this.hass = this._hass;
  }

  getCardSize() { return { full: 11, status: 7, history: 5, compact: 2 }[this._config?.view] || 6; }

  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  connectedCallback() {
    this._timer = setInterval(() => this._tick(), 1000);
    if (this._hass) this._load();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._sureTimer);
    this._ui.sure = false;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    this._server = new Server(hass, this._config.entity);
    const key = `${this._server.signature()}|${hass.themes?.darkMode}|${language(hass)}`;
    if (key === this._last) return;
    const state = this._state();
    if (state !== this._lastState) { this._loaded = 0; this._ui.keep = false; this._ui.sure = false; this._lastState = state; }
    this._last = key;
    this._ui.wait = null;   // the answer to the last action is here
    this._render();
    this._load();
  }

  _t(key, ...args) { return translate(this._hass, key, ...args); }

  _n(value, digits = 0) {
    return new Intl.NumberFormat(language(this._hass), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
  }

  _duration(seconds) {
    const s = Math.max(0, Math.round(seconds));
    if (s < 90) return `${s} ${this._t('s')}`;
    if (s < 5400) return `${Math.round(s / 60)} ${this._t('min')}`;
    if (s < 48 * 3600) return `${new Intl.NumberFormat(language(this._hass), { maximumFractionDigits: s < 36000 ? 1 : 0 }).format(s / 3600)} ${this._t('h')}`;
    return `${Math.round(s / 86400)} ${this._t('d')}`;
  }

  _clock(ms) {
    const day = new Date(ms).toDateString() === new Date().toDateString() ? {} : { weekday: 'short' };
    const zone = this._hass.locale?.time_zone === 'server' ? this._hass.config?.time_zone : undefined;
    const hour12 = { 12: true, 24: false }[this._hass.locale?.time_format];
    return new Date(ms).toLocaleString(language(this._hass), { ...day, hour: '2-digit', minute: '2-digit', timeZone: zone, hour12 });
  }

  _state() {
    const s = this._server?.get('status');
    return usable(s) ? s.state : 'offline';
  }

  // -- history ------------------------------------------------------------------------ //
  async _load() {
    if (this._loading || !this.isConnected || !this._hass?.callWS || Date.now() - (this._loaded || 0) < HISTORY_EVERY) return;
    const status = this._server?.id('status');
    if (!status) return;
    const power = this._server.id('power');
    const wanted = this._config.entity;
    this._loading = true;
    this._loaded = Date.now();
    try {
      const end = Date.now();
      const res = await this._hass.callWS({ type: 'history/history_during_period', start_time: new Date(end - DAY).toISOString(),
        end_time: new Date(end).toISOString(), entity_ids: power ? [status, power] : [status],
        minimal_response: true, no_attributes: true, significant_changes_only: false });
      const read = (id) => (res[id] || []).map((x) => [Math.max(end - DAY, (x.lc ?? x.lu) * 1000), x.s]);
      if (wanted === this._config.entity) this._history = { start: end - DAY, end, status: read(status), power: power ? read(power) : [] };
    } catch (err) {
      this._history = this._history || { start: 0, end: 0, status: [], power: [] };   // the recorder may be off
    }
    this._loading = false;
    this._render();
  }

  // stretches of one state; a restart of Home Assistant (unavailable) does not interrupt them
  _stretches() {
    const h = this._history;
    if (!h) return [];
    const out = [];
    for (const [at, s] of h.status) {
      if (!BANDS[s]) continue;
      const last = out[out.length - 1];
      if (last && last.state === s) continue;
      if (last) last.to = at;
      out.push({ state: s, from: at, to: h.end });
    }
    return out;
  }

  _since() {
    const on = (s) => s === 'awake' || s === 'busy';
    const list = this._stretches();
    const state = this._state();
    const last = list[list.length - 1];
    if (!last || (last.state !== state && !(on(last.state) && on(state)))) return '';
    let i = list.length - 1;
    while (i > 0 && (list[i - 1].state === last.state || (on(list[i - 1].state) && on(last.state)))) i--;
    if (list[i].from <= this._history.start + 60000) return this._t('sinceDay');
    return this._t('since', this._duration((Date.now() - list[i].from) / 1000));
  }

  // -- parts -------------------------------------------------------------------------- //
  _boot() {
    const at = time(this._server.get('last_wake'));
    if (this._state() !== 'waking' || !at) return null;
    const took = Math.max(0, (Date.now() - at) / 1000);
    const total = num(this._server.get('typical_boot')) || 0;
    return { took, total, pct: total ? Math.min(97, (100 * took) / total) : 50, left: Math.max(0, total - took) };
  }

  _tick() {
    const boot = this._hass && this._server && this._boot();
    if (boot && boot.left < 1 && this._card.querySelector('.bootleft')) this._render();
    else if (boot) {
      const set = (sel, fn) => { const el = this._card.querySelector(sel); if (el) fn(el); };
      set('.bootbar', (el) => { el.style.width = `${boot.pct}%`; });
      set('.boottime', (el) => { el.textContent = this._t('booting', this._duration(boot.took)); });
      set('.bootleft', (el) => { el.textContent = String(Math.round(boot.left)); });
    }
    if (this._hass && Date.now() - (this._loaded || 0) >= HISTORY_EVERY) this._load();
  }

  _header(name, state) {
    const up = Object.values(this._server.get('awake', 'binary_sensor')?.attributes?.services || {});
    const seen = this._server.get('status')?.last_changed;
    const line = state !== 'offline' ? this._t('live') : seen ? this._t('lastSeen', this._clock(Date.parse(seen))) : this._t('offline');
    return `<div class="head">${LOGO}<div class="grow"><h2>${esc(name)}</h2><p class="sub">${esc(line)}</p></div>
      ${up.length && state !== 'offline' && state !== 'asleep' ? `<span class="services">${esc(this._t('services', up.filter(Boolean).length, up.length))}</span>` : ''}</div>`;
  }

  _progress(state) {
    const boot = this._boot();
    if (boot) {
      return `<div style="--fill:#ff9a2e"><div class="bar"><span class="bootbar" style="width:${boot.pct}%"></span></div>
        <div class="under"><b class="boottime">${esc(this._t('booting', this._duration(boot.took)))}</b>${boot.total ? `<span>${esc(this._t('usually', this._duration(boot.total)))}</span>` : ''}</div></div>`;
    }
    const held = this._held();
    if (held) return `<div class="under" style="margin:0"><b>${esc(held)}</b></div>`;
    const left = num(this._server.get('sleep_in'));
    if (state !== 'awake' || left === null || !this._autoSleep()) return '';
    const idle = num(this._server.get('idle')) || 0;
    const pct = idle + left > 0 ? (100 * idle) / (idle + left) : 100;
    return `<div><div class="bar"><span style="width:${pct.toFixed(1)}%"></span></div><div class="under"><b>${esc(this._t('sleepsIn', this._duration(left)))}</b>
      <span>${esc(this._t('autoSleep'))}</span></div></div>`;
  }

  _autoSleep() { return this._server.canSleep && this._server.get('auto_sleep', 'switch')?.state !== 'off'; }

  _held() {
    const until = this._server.get('keep_awake_until');
    if (until?.attributes?.until_stopped) return this._t('heldForever');
    const at = time(until);
    return at && at > Date.now() ? this._t('heldUntil', this._clock(at)) : '';
  }

  _hero(state) {
    const watts = num(this._server.get('power'));
    const boot = this._boot();
    const since = this._since();
    const line = since && { awake: this._t('sinceAwake', since), busy: this._t('sinceAwake', since), asleep: this._t('sinceAsleep', since) }[state];
    let big = '';
    if (boot) big = boot.left >= 1 ? `<span class="bootleft">${Math.round(boot.left)}</span><small> ${esc(this._t('left'))}</small>` : '';
    else if (watts !== null && state !== 'offline') big = `${esc(this._n(watts, watts < 10 ? 1 : 0))}<small> W</small>`;
    return `<div class="hero"><div class="grow"><p class="verdict">${esc(this._t(state))}</p>${big ? `<p class="big">${big}</p>` : ''}
      ${line ? `<p class="sub" style="margin-top:${big ? 8 : 4}px">${esc(line)}</p>` : ''}</div>
      ${drawServer(state, 112, this._t(state), COLORS[this._mode].glow)}</div>${this._progress(state)}`;
  }

  _tiles(state) {
    const s = this._server;
    const tiles = [];
    const add = (key, label, value, note, text) => tiles.push(`<button class="tile" data-info="${esc(s.id(key))}"><span class="sub">${esc(label)}</span>
      <span class="val${text ? ' text' : ''}">${esc(value)}</span><span class="sub">${esc(note || '\u00a0')}</span></button>`);
    const energy = num(s.get('energy_today'));
    const cost = num(s.get('cost_today'));
    if (energy !== null) {
      let price = '';
      if (cost !== null) {
        const unit = s.get('cost_today').attributes.unit_of_measurement;
        try { price = new Intl.NumberFormat(language(this._hass), { style: 'currency', currency: unit }).format(cost); } catch (e) { price = `${this._n(cost, 2)} ${unit || ''}`; }
      }
      add('energy_today', this._t('energy'), `${this._n(energy, 2)} kWh`, price);
    }
    const woke = time(s.get('last_wake'));
    const took = num(s.get('last_boot'));
    if (woke && state !== 'waking') add('last_wake', this._t('lastWake'), this._t('ago', this._duration((Date.now() - woke) / 1000)), took ? this._t('bootTook', this._duration(took)) : '');
    const by = s.get('kept_awake_by');
    if (usable(by) && state !== 'asleep') add('kept_awake_by', this._t('keptBy'), by.state, '', true);
    const next = time(s.get('next_wake'));
    if (next && next > Date.now()) add('next_wake', this._t('nextWake'), this._clock(next), this._t('scheduled'));
    const use = time(s.get('predicted_use'));
    if (use && use > Date.now()) {
      const share = Number(s.get('predicted_use').attributes.share);
      add('predicted_use', this._t('nextUse'), this._clock(use), share ? this._t('likely', Math.round(share * 100)) : '');
    }
    return tiles.length ? `<div class="tiles">${tiles.slice(0, 4).join('')}</div>` : '';
  }

  _alert() {
    const disk = this._server.get('disk_problem');
    if (disk?.state !== 'on') return '';
    const text = (disk.attributes.warnings || []).join(', ') || disk.attributes.error || '';
    return `<div class="alert" role="status">${icon('warn')}<div><b>${esc(this._t('disk'))}</b><span>${esc(text)}</span></div></div>`;
  }

  _sleepButton(short) {
    const id = this._server.id('sleep', 'button');
    if (!id) return '';
    return `<button data-key="sleep" data-sleep="${esc(id)}" class="${this._ui.sure ? 'sure' : ''}">${short && this._ui.sure ? '' : icon('moon')}${esc(this._t(this._ui.sure ? 'sure' : 'sleep'))}</button>`;
  }

  _wakeButton() {
    const id = this._server.id('wake', 'button');
    return id ? `<button data-key="wake" class="primary" data-press="${esc(id)}">${icon('power')}${esc(this._t('wake'))}</button>` : '';
  }

  _actions(state) {
    let html = '';
    if (state === 'asleep') html = this._wakeButton();
    if (state === 'awake' || state === 'busy') {
      const keep = this._server.id('keep_awake', 'number');
      if (keep && this._ui.keep) {
        return `<div class="pick"><span class="sub">${esc(this._t('keepFor'))}</span>${KEEP_HOURS.map((h) =>
          `<button data-key="keep${h}" data-keep="${esc(keep)}" data-hours="${h}">${h} ${esc(this._t('h'))}</button>`).join('')}
          <button data-key="keep-close" data-ui="keep" aria-label="${esc(this._t('cancel'))}">✕</button></div>`;
      }
      if (keep) {
        html += this._held() ? `<button data-key="keep" data-keep="${esc(keep)}" data-hours="0">${icon('cup')}${esc(this._t('keep'))}: ${esc(this._t('end'))}</button>`
          : `<button data-key="keep" data-ui="keep">${icon('cup')}${esc(this._t('keep'))}</button>`;
      }
      html += this._sleepButton();
    }
    return html ? `<div class="actions">${html}</div>` : '';
  }

  _chart() {
    const h = this._history;
    if (!h) return `<p class="sub">${esc(this._t('loading'))}</p>`;
    const list = this._stretches();
    if (!list.length) return `<p class="sub">${esc(this._t('noData'))}</p>`;
    const points = h.power.map(([at, v]) => [at, v === '' || !isFinite(Number(v)) ? null : Number(v)]);
    const curve = points.some((p) => p[1] !== null);
    const left = curve ? 44 : 0;
    const X = (at) => left + ((at - h.start) / DAY) * (444 - left);
    const bandY = curve ? 200 : 4;
    const bandH = curve ? 14 : 26;
    const bands = list.map((b) => `<rect x="${X(b.from).toFixed(1)}" y="${bandY}" width="${Math.max(1.5, X(b.to) - X(b.from)).toFixed(1)}" height="${bandH}" fill="${BANDS[b.state]}"/>`).join('');
    let graph = '';
    if (curve) {
      const peak = Math.max(...points.map((p) => p[1] || 0), 1);
      const step = 10 ** Math.floor(Math.log10(peak));
      const top = [1, 2, 4, 5, 10].map((m) => m * step).find((m) => m >= peak);
      const Y = (v) => 184 - (v / top) * 170;
      // one peak per bucket, so a day with thousands of values stays light; steps, as a sensor holds its value
      const buckets = new Map();
      for (const [at, v] of points) {
        const b = Math.floor(((at - h.start) / DAY) * 288);
        const old = buckets.get(b);
        if (!old || v === null || (old[1] ?? -1) <= v) buckets.set(b, [at, v]);
      }
      let d = '';
      let prev = null;
      for (const [at, v] of buckets.values()) {
        if (prev !== null) d += `H${X(at).toFixed(1)}`;
        if (v !== null) d += prev === null ? `M${X(at).toFixed(1)} ${Y(v).toFixed(1)}` : `V${Y(v).toFixed(1)}`;
        prev = v;
      }
      if (prev !== null) d += 'H438';
      graph = `<path d="M44 14H444M44 99H444M44 184H444" stroke="var(--net)"/><g font-size="15" fill="var(--sub)" text-anchor="end">
        ${[[top, 18], [top / 2, 103], [0, 188]].map(([v, y]) => `<text x="37" y="${y}">${esc(this._n(v, v % 1 ? 1 : 0))}${y === 18 ? ' W' : ''}</text>`).join('')}</g>
        <path d="${d}" fill="none" stroke="var(--acc)" stroke-width="2.2" stroke-linejoin="round"/>`;
    }
    const labelY = bandY + bandH + 19;
    const awake = list.filter((b) => b.state === 'awake' || b.state === 'busy').reduce((t, b) => t + b.to - b.from, 0) / 1000;
    const seen = [...new Set(list.map((b) => b.state))];
    return `<div class="between"><b>${esc(this._t('day'))}</b><span class="sub">${esc(this._t('awakeFor', this._duration(awake)))}</span></div>
      <svg class="chart" viewBox="0 0 444 ${labelY + 6}" role="img" aria-label="${esc(`${this._t('day')}: ${this._t('awakeFor', this._duration(awake))}`)}">${graph}
        <clipPath id="b"><rect x="${left}" y="${bandY}" width="${444 - left}" height="${bandH}" rx="5"/></clipPath><g clip-path="url(#b)">${bands}</g>
        <g font-size="15" fill="var(--sub)"><text x="${left}" y="${labelY}">${esc(this._t('yesterday'))}</text><text x="${left + (444 - left) / 2}" y="${labelY}" text-anchor="middle">${esc(this._t('half'))}</text>
        <text x="444" y="${labelY}" text-anchor="end">${esc(this._t('nowAxis'))}</text></g></svg>
      <div class="legend">${Object.keys(BANDS).filter((s) => seen.includes(s)).map((s) => `<span><i style="background:${BANDS[s]}"></i>${esc(this._t(s))}</span>`).join('')}</div>`;
  }

  _jobs(jobs) {
    return `<div>${jobs.map((j) => {
      const a = j.sensor.attributes;
      const running = j.sensor.state === 'running';
      const full = a.friendly_name || j.sensor.entity_id;
      const label = this._server.name && full.startsWith(this._server.name) ? full.slice(this._server.name.length).trim() || full : full;
      const next = Date.parse(a.next_run);
      const detail = running && a.current ? `${a.step}/${a.steps} ${a.current}` : j.sensor.state === 'error' && a.message ? a.message
        : next > Date.now() ? this._t('next', this._clock(next)) : '';
      const id = running ? j.cancel : j.run;
      return `<div class="row"><div class="grow"><b>${esc(label)}</b><p class="sub"><span class="st-${esc(j.sensor.state)}">${esc(this._t(usable(j.sensor) ? j.sensor.state : 'offline'))}</span>${detail ? ` · ${esc(detail)}` : ''}</p>
        ${running && a.steps ? `<div class="bar"><span style="width:${Math.round((100 * (a.step || 0)) / a.steps)}%"></span></div>` : ''}</div>
        ${id ? `<button data-key="${esc(id)}" data-press="${esc(id)}">${esc(this._t(running ? 'cancel' : 'run'))}</button>` : ''}</div>`;
    }).join('')}</div>`;
  }

  _switches(flags) {
    return `<div>${flags.map((f) => {
      const s = this._server.get(f, 'switch');
      const on = this._ui.wait?.key === f ? this._ui.wait.on : s?.state === 'on';
      return `<div class="row"><div class="grow"><b>${esc(this._t(f))}</b><p class="sub">${esc(this._t(`${f}_note`))}</p></div>
        <button class="toggle" role="switch" aria-checked="${on}" aria-label="${esc(this._t(f))}" data-key="${esc(f)}" data-toggle="${esc(this._server.id(f, 'switch'))}"><i></i></button></div>`;
    }).join('')}</div>`;
  }

  _lower() {
    const jobs = this._config.show_jobs ? this._server.jobs : [];
    const flags = this._config.show_switches ? this._server.flags : [];
    const tabs = ['history', ...(jobs.length ? ['jobs'] : []), ...(flags.length ? ['switches'] : [])];
    const tab = tabs.includes(this._ui.tab) ? this._ui.tab : tabs[0];
    const bar = tabs.length > 1 ? `<div class="tabs">${tabs.map((t) => `<button data-key="tab-${t}" data-tab="${t}" aria-pressed="${t === tab}">${esc(this._t(t))}</button>`).join('')}</div>` : '';
    return `${bar}<div>${tab === 'jobs' ? this._jobs(jobs) : tab === 'switches' ? this._switches(flags) : this._chart()}</div>`;
  }

  _compact(name, state) {
    const facts = [];
    const watts = num(this._server.get('power'));
    const energy = num(this._server.get('energy_today'));
    const left = num(this._server.get('sleep_in'));
    if (state !== 'offline') {
      if (watts !== null) facts.push(`${this._n(watts, watts < 10 ? 1 : 0)} W`);
      if (state === 'awake' && this._held()) facts.push(this._held());
      else if (state === 'awake' && left !== null && this._autoSleep()) facts.push(this._t('sleepsIn', this._duration(left)));
      else if (state !== 'asleep' && energy !== null) facts.push(`${this._n(energy, 2)} kWh`);
      const since = this._since();
      if (since && facts.length < 2) facts.unshift(since);
    } else facts.push(this._t('lastSeen', this._clock(Date.parse(this._server.get('status')?.last_changed || new Date()))));
    const button = state === 'asleep' ? this._wakeButton() : state === 'awake' || state === 'busy' ? this._sleepButton(true) : '';
    return `<div class="small">${drawServer(state, 58, this._t(state), COLORS[this._mode].glow)}<div class="grow"><h2>${esc(name)}</h2><p class="state t-${esc(state)}">${esc(this._t(state))}</p>
      <p class="sub">${esc(facts.join(' · '))}</p></div>${button}</div>`;
  }

  _missing() {
    const any = servers(this._hass).length;
    return `<div class="stack"><div class="head">${LOGO}<div class="grow"><b>${esc(this._t(any ? 'gone' : 'none'))}</b><p class="sub">${esc(this._t(any ? 'goneHint' : 'noneHint'))}</p></div></div>
      ${any ? '' : `<a class="btn primary" href="/config/integrations/dashboard/add?domain=${DOMAIN}">${esc(this._t('setup'))}</a>`}</div>`;
  }

  _render() {
    if (!this._hass || !this._config || !this._server) return;
    const theme = this._config.theme;
    this._mode = theme === 'auto' ? (this._hass.themes?.darkMode ? 'dark' : 'light') : theme;
    for (const [k, v] of Object.entries(COLORS[this._mode])) this._card.style.setProperty(`--${k}`, v);
    const view = this._config.view;
    const state = this._state();
    const name = this._config.name || this._server.name;
    let html;
    if (!this._server.id('status')) html = this._missing();
    else if (view === 'compact') html = this._compact(name, state);
    else {
      const parts = [this._header(name, state)];
      if (view !== 'history') parts.push(this._hero(state), this._actions(state));
      if (this._ui.fail) parts.push(`<p class="fail" role="alert">${esc(this._ui.fail)}</p>`);
      if (view !== 'history') parts.push(this._alert(), this._tiles(state));
      if (view === 'full') parts.push(this._lower());
      if (view === 'history') parts.push(`<div>${this._chart()}</div>`);
      html = `<div class="stack">${parts.join('')}</div>`;
    }
    if (view === 'compact' && this._ui.fail) html += `<p class="fail" role="alert">${esc(this._ui.fail)}</p>`;
    this._card.classList.toggle('compact', view === 'compact');
    const wait = this._ui.wait?.key;
    if (html === this._html && wait === this._shown) return;
    this._html = html;
    this._shown = wait;
    const focus = this.shadowRoot.activeElement?.dataset?.key;   // keep the keyboard where it was
    this._card.innerHTML = html;
    if (wait) [...this._card.querySelectorAll('[data-key]')].find((el) => el.dataset.key === wait)?.setAttribute('aria-busy', 'true');
    if (focus) [...this._card.querySelectorAll('[data-key]')].find((el) => el.dataset.key === focus)?.focus();
  }

  // -- actions ------------------------------------------------------------------------ //
  // The integration may need up to 10 seconds to report the new state. Until then the button is dimmed.
  async _call(button, domain, service, data) {
    const wait = { key: button.dataset.key, on: button.getAttribute('aria-checked') !== 'true' };
    this._ui.fail = '';
    this._ui.wait = wait;
    this._render();
    setTimeout(() => { if (this._ui.wait === wait) { this._ui.wait = null; this._render(); } }, 12000);
    try {
      await this._hass.callService(domain, service, data);
    } catch (err) {
      this._ui.wait = null;
      this._ui.fail = this._t('failed', err?.message || err);
    }
    this._render();
  }

  _click(e) {
    const b = e.target.closest('button');
    if (!b || !this._hass || b.getAttribute('aria-busy')) return;
    const d = b.dataset;
    if (d.info) this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: d.info }, bubbles: true, composed: true }));
    if (d.press) this._call(b, 'button', 'press', { entity_id: d.press });
    if (d.toggle) this._call(b, 'switch', b.getAttribute('aria-checked') === 'true' ? 'turn_off' : 'turn_on', { entity_id: d.toggle });
    if (d.tab) { this._ui.tab = d.tab; this._render(); }
    if (d.ui === 'keep') { this._ui.keep = !this._ui.keep; this._render(); }
    if (d.keep) { this._ui.keep = false; this._call(b, 'number', 'set_value', { entity_id: d.keep, value: Number(d.hours) }); }
    if (d.sleep) {
      clearTimeout(this._sureTimer);
      if (this._ui.sure) {
        this._ui.sure = false;
        this._call(b, 'button', 'press', { entity_id: d.sleep });
      } else {   // a second tap confirms, so nobody puts a server to sleep by accident
        this._ui.sure = true;
        this._sureTimer = setTimeout(() => { this._ui.sure = false; this._render(); }, 4000);
        this._render();
      }
    }
  }
}

// -- visual editor: the server is chosen already, everything else has a sensible default ------- //
const EDITOR_CSS = `
  :host { display: block; color: var(--primary-text-color); font-family: var(--ha-font-family-body, Roboto), system-ui, sans-serif; line-height: 1.4; }
  .form { display: flex; flex-direction: column; gap: 20px; }
  .field { display: flex; flex-direction: column; gap: 7px; font-size: 14px; font-weight: 600; }
  select, input[type=text] { box-sizing: border-box; width: 100%; height: 46px; font: inherit; font-size: 15px; font-weight: 400; color: var(--primary-text-color);
    background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 12px; padding: 0 12px; }
  select option { background: var(--card-background-color); }
  .found { display: flex; flex-direction: column; gap: 8px; font-size: 15px; }
  .found div { display: flex; align-items: center; gap: 10px; min-height: 28px; }
  .found span { flex: 1; }
  .found svg { flex: none; color: var(--success-color, #43a047); }
  .found .todo svg { color: var(--warning-color, #ff9800); }
  .found button, .found a { font: inherit; font-size: 14px; font-weight: 600; min-height: 44px; padding: 0 14px; border: 0; border-radius: 12px; cursor: pointer; display: flex; align-items: center;
    background: var(--primary-color); color: var(--text-primary-color, #fff); text-decoration: none; white-space: nowrap; }
  .found a { background: var(--secondary-background-color); color: var(--primary-text-color); }
  .seg { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 4px; padding: 4px; border-radius: 15px; background: var(--secondary-background-color); }
  .seg button { font: inherit; font-size: 14px; font-weight: 600; min-height: 44px; padding: 0 4px; border: 0; border-radius: 11px; cursor: pointer; background: transparent; color: var(--secondary-text-color); }
  .seg button[aria-pressed=true] { background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 1px 3px rgba(0,0,0,.25); }
  .checks { display: flex; flex-wrap: wrap; gap: 4px 24px; }
  .checks label { display: flex; align-items: center; gap: 10px; min-height: 44px; font-size: 15px; font-weight: 400; cursor: pointer; }
  .checks input { width: 20px; height: 20px; accent-color: var(--primary-color); }
  :is(button, a, select, input):focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
`;

class WakeOnDemandCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `<style>${EDITOR_CSS}</style><div class="form"></div>`;
    this._form = this.shadowRoot.querySelector('.form');
    this._form.addEventListener('click', (e) => this._click(e));
    this._form.addEventListener('change', (e) => this._change(e));
    this._form.addEventListener('input', (e) => { if (e.target.type === 'text') this._change(e); });
  }

  setConfig(config) { this._config = config; this._render(); }

  set hass(hass) { this._hass = hass; this._render(); }

  _t(key, ...args) { return translate(this._hass, key, ...args); }

  _found(server) {
    const row = (done, text, extra = '') => `<div class="${done ? '' : 'todo'}">${icon(done ? 'check' : 'info')}<span>${esc(text)}</span>${extra}</div>`;
    const help = (page) => `<a href="${DOCS}/${page}" target="_blank" rel="noreferrer">${esc(this._t('how'))}</a>`;
    const rows = [row(true, this._t(server.canSleep ? 'fWakeSleep' : 'fWake'))];
    if (!server.canSleep) rows.push(row(false, this._t('fNoSleep'), help('sleeping.md')));
    const auto = server.canSleep && server.get('auto_sleep', 'switch');
    // the switch is also on when no idle time is configured, only the countdown proves that auto-sleep works
    if (auto?.state === 'off') rows.push(row(false, this._t('fNoAuto'), `<button data-key="on" data-on="${esc(auto.entity_id)}">${esc(this._t('turnOn'))}</button>`));
    else if (num(server.get('sleep_in')) !== null) rows.push(row(true, this._t('fAuto')));
    rows.push(server.id('power') ? row(true, this._t('fPower')) : row(false, this._t('fNoPower'), help('statistics.md#energy-and-costs')));
    const jobs = server.jobs.length;
    if (jobs) rows.push(row(true, jobs === 1 ? this._t('fJob') : this._t('fJobs', jobs)));
    return `<div class="found">${rows.join('')}</div>`;
  }

  _render() {
    if (!this._hass || !this._config) return;
    const c = this._config;
    const list = servers(this._hass);
    const server = new Server(this._hass, c.entity);
    const seg = (field, label, options, value) => `<div class="field" role="group" aria-label="${esc(this._t(label))}">${esc(this._t(label))}<div class="seg">${options.map((o) =>
      `<button data-key="${field}-${o}" data-field="${field}" data-value="${o}" aria-pressed="${o === value}">${esc(this._t(o))}</button>`).join('')}</div></div>`;
    const check = (field) => `<label><input type="checkbox" data-key="${field}" data-field="${field}" ${c[field] === false ? '' : 'checked'}>${esc(this._t(field === 'show_jobs' ? 'jobs' : 'switches'))}</label>`;
    const known = list.some((s) => s.device === server.device);
    const html = `
      <label class="field">${esc(this._t('edServer'))}<select data-key="entity" data-field="entity">${known ? '' : '<option value="" selected></option>'}
        ${list.map((s) => `<option value="${esc(s.entity)}" ${s.device === server.device ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>
      ${known ? this._found(server) : `<p>${esc(this._t(list.length ? 'goneHint' : 'noneHint'))}</p>`}
      ${seg('view', 'edView', VIEWS, c.view || 'full')}${seg('theme', 'edTheme', THEMES, c.theme || 'auto')}
      <label class="field">${esc(this._t('edName'))}<input type="text" data-key="name" data-field="name" placeholder="${esc(server.name)}"></label>
      ${(c.view || 'full') === 'full' ? `<div class="field" role="group" aria-label="${esc(this._t('edShow'))}">${esc(this._t('edShow'))}<div class="checks">${check('show_jobs')}${check('show_switches')}</div></div>` : ''}`;
    if (html !== this._html) {
      this._html = html;
      const focus = this.shadowRoot.activeElement?.dataset?.key;
      this._form.innerHTML = html;
      if (focus) [...this._form.querySelectorAll('[data-key]')].find((el) => el.dataset.key === focus)?.focus();
    }
    const name = this._form.querySelector('input[type=text]');
    if (name.value !== (c.name || '') && this.shadowRoot.activeElement !== name) name.value = c.name || '';
  }

  _set(field, value) {
    const config = { ...this._config };
    const standard = { view: 'full', theme: 'auto', name: '', show_jobs: true, show_switches: true }[field];
    if (value === standard) delete config[field]; else config[field] = value;   // keeps the YAML short
    this._config = config;
    this._render();
    this.dispatchEvent(new CustomEvent('config-changed', { detail: { config }, bubbles: true, composed: true }));
  }

  _click(e) {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.field) this._set(b.dataset.field, b.dataset.value);
    if (b.dataset.on) this._hass.callService('switch', 'turn_on', { entity_id: b.dataset.on });
  }

  _change(e) {
    const el = e.target;
    if (!el.dataset.field || (el.type === 'text' && el.value === (this._config.name || '')) || (el.dataset.field === 'entity' && !el.value)) return;
    this._set(el.dataset.field, el.type === 'checkbox' ? el.checked : el.value);
  }
}

if (!customElements.get('wake-on-demand-card-editor')) customElements.define('wake-on-demand-card-editor', WakeOnDemandCardEditor);

if (!customElements.get('wake-on-demand-card')) {
  customElements.define('wake-on-demand-card', WakeOnDemandCard);
  const browser = { language: navigator.language };
  window.customCards = window.customCards || [];
  window.customCards.push({ type: 'wake-on-demand-card', name: 'Wake on Demand', description: translate(browser, 'description'), preview: true,
    documentationURL: `${DOCS}/homeassistant/integration.md#dashboard-card`,
    // Home Assistant 2026.6 and later: offered when someone picks an entity of a server
    getEntitySuggestion: (hass, entityId) => {
      const e = hass.entities?.[entityId];
      if (!e || e.platform !== DOMAIN) return null;
      const server = servers(hass).find((s) => s.device === e.device_id);
      if (!server) return null;
      const config = { type: 'custom:wake-on-demand-card', entity: server.entity };
      return [{ label: translate(hass, 'sugFull'), config }, { label: translate(hass, 'sugCompact'), config: { ...config, view: 'compact' } }];
    } });
}
