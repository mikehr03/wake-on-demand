/* Wake on Demand card: status, boot progress, jobs and costs of one server at a glance.
 *
 *   type: custom:wake-on-demand-card
 *   entity: sensor.big_status        # any entity of the server's device
 *   name: Big                        # optional
 *   show_jobs: true                  # optional
 *
 * The integration loads this file itself; no resource needs to be added.
 */
const DOMAIN = 'wake_on_demand';
const TEXT = {
  en: { asleep: 'Asleep', waking: 'Waking', awake: 'Awake', busy: 'Busy', unknown: 'Unknown', wake: 'Wake',
    sleep: 'Sleep', keep: 'Keep awake 2 h', run: 'Run', cancel: 'Cancel', today: 'today', sleepsIn: 'sleeps in',
    usual: 'Usually needed', next: 'Next use', boot: 'Booting', disk: 'Disk problem', jobs: 'Jobs',
    never: 'never run', running: 'running', ok: 'ok', error: 'error', cancelled: 'cancelled', pick: 'Pick an entity of a Wake on Demand server' },
  de: { asleep: 'Schläft', waking: 'Startet', awake: 'Wach', busy: 'Beschäftigt', unknown: 'Unbekannt', wake: 'Wecken',
    sleep: 'Schlafen', keep: '2 h wach halten', run: 'Starten', cancel: 'Abbrechen', today: 'heute', sleepsIn: 'schläft in',
    usual: 'Meist gebraucht', next: 'Nächste Nutzung', boot: 'Startet', disk: 'Plattenproblem', jobs: 'Jobs',
    never: 'nie gelaufen', running: 'läuft', ok: 'ok', error: 'Fehler', cancelled: 'abgebrochen', pick: 'Wähle eine Entität eines Wake-on-Demand-Servers' },
};

function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function duration(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  if (s < 90) return `${s} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

class WakeOnDemandCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity) throw new Error('entity is required (any entity of the server)');
    this._config = { show_jobs: true, ...config };
    if (!this.shadowRoot) {
      this.attachShadow({ mode: 'open' });
      this.shadowRoot.addEventListener('click', (e) => this._click(e));
    }
  }

  static getConfigElement() {
    return document.createElement('wake-on-demand-card-editor');
  }

  static getStubConfig(hass) {
    const e = Object.values(hass.entities || {}).find((x) => x.platform === DOMAIN && x.translation_key === 'status');
    return { entity: e ? e.entity_id : '' };
  }

  getCardSize() { return 4; }

  set hass(hass) {
    this._hass = hass;
    const key = this._signature();
    if (key !== this._last) {
      this._last = key;
      this._render();
    }
    // keep the boot bar moving while it wakes
    clearTimeout(this._timer);
    if (this._find('status')?.state === 'waking') this._timer = setTimeout(() => this._render(), 1000);
  }

  _t(k) {
    const lang = (this._hass?.locale?.language || this._hass?.language || 'en').slice(0, 2);
    return (TEXT[lang] || TEXT.en)[k] || TEXT.en[k] || k;
  }

  _entities() {
    const hass = this._hass;
    const reg = hass.entities || {};
    const own = reg[this._config.entity];
    if (!own || !own.device_id) return [];
    return Object.values(reg).filter((e) => e.device_id === own.device_id && e.platform === DOMAIN);
  }

  _find(tkey, domain) {
    const e = this._entities().find((x) => x.translation_key === tkey && (!domain || x.entity_id.startsWith(domain + '.')));
    return e ? this._hass.states[e.entity_id] : undefined;
  }

  _signature() {
    if (!this._hass) return '';
    return this._entities().map((e) => {
      const s = this._hass.states[e.entity_id];
      return s ? `${e.entity_id}=${s.state}|${s.last_updated}` : e.entity_id;
    }).join(';');
  }

  _jobs() {
    const ents = this._entities();
    const jobs = {};
    for (const e of ents) {
      const s = this._hass.states[e.entity_id];
      const job = s?.attributes?.job;
      if (!job) continue;
      jobs[job] = jobs[job] || {};
      if (e.translation_key === 'job_status') jobs[job].sensor = s;
      if (e.translation_key === 'job_run') jobs[job].run = e.entity_id;
      if (e.translation_key === 'job_cancel') jobs[job].cancel = e.entity_id;
    }
    return Object.entries(jobs).filter(([, j]) => j.sensor);
  }

  _render() {
    if (!this.shadowRoot || !this._hass) return;
    const hass = this._hass;
    const status = this._find('status');
    if (!status) {
      this.shadowRoot.innerHTML = `<ha-card><div class="pad muted">${esc(this._t('pick'))}</div></ha-card>`;
      return;
    }
    const device = hass.devices?.[hass.entities[this._config.entity]?.device_id];
    const name = this._config.name || device?.name_by_user || device?.name || '';
    const state = status.state;
    const wake = this._find('wake', 'button');
    const sleep = this._find('sleep', 'button');
    const keep = this._find('keep_awake', 'number');
    const cost = this._find('cost_today');
    const energy = this._find('energy_today');
    const power = this._find('power');
    const sleepIn = this._find('sleep_in');
    const disk = this._find('disk_problem');
    const pred = this._find('predicted_use');
    const lastWake = this._find('last_wake');
    const typical = this._find('typical_boot');

    let boot = '';
    if (state === 'waking' && lastWake && !isNaN(Date.parse(lastWake.state))) {
      const took = (Date.now() - Date.parse(lastWake.state)) / 1000;
      const total = Number(typical?.state) || 0;
      const pct = total ? Math.min(98, Math.round((100 * took) / total)) : 50;
      boot = `<div class="boot"><div class="bar"><span style="width:${pct}%"></span></div>
        <div class="muted small">${esc(this._t('boot'))} ${esc(duration(took))}${total ? ` / ~${esc(duration(total))}` : ''}</div></div>`;
    }
    const facts = [];
    if (power && power.state !== 'unavailable' && power.state !== 'unknown') facts.push(`${Math.round(Number(power.state))} W`);
    if (energy && !isNaN(Number(energy.state))) facts.push(`${Number(energy.state).toFixed(2)} kWh ${esc(this._t('today'))}`);
    if (cost && !isNaN(Number(cost.state))) facts.push(`${Number(cost.state).toFixed(2)} ${esc(cost.attributes.unit_of_measurement || '')}`);
    if (sleepIn && Number(sleepIn.state) > 0 && state === 'awake') facts.push(`${esc(this._t('sleepsIn'))} ${esc(duration(sleepIn.state))}`);

    let predHtml = '';
    if (pred) {
      const usual = (pred.attributes.usual || []).slice(0, 4).join(', ');
      const at = Date.parse(pred.state);
      const when = isNaN(at) ? '' : new Date(at).toLocaleString(hass.locale?.language || undefined,
        { weekday: 'short', hour: '2-digit', minute: '2-digit' });
      if (when || usual) predHtml = `<div class="muted small">${when ? `${esc(this._t('next'))}: ${esc(when)}` : ''}${when && usual ? ' · ' : ''}${usual ? `${esc(this._t('usual'))}: ${esc(usual)}` : ''}</div>`;
    }

    let jobsHtml = '';
    const jobs = this._config.show_jobs ? this._jobs() : [];
    if (jobs.length) {
      jobsHtml = `<div class="jobs"><div class="label">${esc(this._t('jobs'))}</div>${jobs.map(([, j]) => {
        const s = j.sensor;
        const running = s.state === 'running';
        const detail = running && s.attributes.current ? ` – ${s.attributes.step}/${s.attributes.steps} ${s.attributes.current}` :
          (s.attributes.message ? ` – ${s.attributes.message}` : '');
        const btn = running ? (j.cancel ? `<button data-press="${esc(j.cancel)}">${esc(this._t('cancel'))}</button>` : '') :
          (j.run ? `<button data-press="${esc(j.run)}">${esc(this._t('run'))}</button>` : '');
        const label = s.attributes.friendly_name ? s.attributes.friendly_name.replace(name, '').trim() : s.entity_id;
        return `<div class="job"><span class="dot ${esc(s.state)}"></span><span class="grow">${esc(label)}
          <span class="muted small">${esc(this._t(s.state))}${esc(detail)}</span></span>${btn}</div>`;
      }).join('')}</div>`;
    }

    const actions = [];
    if (wake && state === 'asleep') actions.push(`<button class="primary" data-press="${esc(wake.entity_id)}">${esc(this._t('wake'))}</button>`);
    if (keep && state !== 'asleep') actions.push(`<button data-keep="${esc(keep.entity_id)}">${esc(this._t('keep'))}</button>`);
    if (sleep && state !== 'asleep') actions.push(`<button data-press="${esc(sleep.entity_id)}">${esc(this._t('sleep'))}</button>`);

    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 16px; }
        .head { display: flex; align-items: center; gap: 12px; }
        .name { font-size: 1.15em; font-weight: 600; }
        .grow { flex: 1; min-width: 0; }
        .muted { color: var(--secondary-text-color); }
        .small { font-size: .85em; }
        .pill { padding: 2px 10px; border-radius: 12px; font-size: .85em; font-weight: 600;
                background: var(--secondary-background-color); }
        .pill.awake { background: rgba(67,160,71,.18); color: var(--success-color, #43a047); }
        .pill.waking { background: rgba(255,152,0,.18); color: var(--warning-color, #ff9800); }
        .pill.busy { background: rgba(3,169,244,.18); color: var(--info-color, #039be5); }
        .facts { margin-top: 6px; }
        .boot { margin-top: 10px; }
        .bar { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
        .bar span { display: block; height: 100%; background: var(--warning-color, #ff9800); transition: width 1s linear; }
        .warn { margin-top: 8px; color: var(--error-color, #db4437); font-weight: 600; }
        .jobs { margin-top: 12px; border-top: 1px solid var(--divider-color); padding-top: 8px; }
        .label { font-size: .8em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
        .job { display: flex; align-items: center; gap: 8px; margin-top: 6px; }
        .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--disabled-color, #bbb); flex: none; }
        .dot.running { background: var(--warning-color, #ff9800); }
        .dot.ok { background: var(--success-color, #43a047); }
        .dot.error { background: var(--error-color, #db4437); }
        .actions { display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
        button { font: inherit; border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color);
                 border-radius: 8px; padding: 6px 12px; cursor: pointer; }
        button.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
        .pad { padding: 8px; }
      </style>
      <ha-card>
        <div class="head"><ha-icon icon="mdi:server"></ha-icon><div class="grow"><div class="name">${esc(name)}</div>
          ${facts.length ? `<div class="facts muted small">${facts.join(' · ')}</div>` : ''}</div>
          <span class="pill ${esc(state)}">${esc(this._t(state) || state)}</span></div>
        ${boot}
        ${disk && disk.state === 'on' ? `<div class="warn">⚠ ${esc(this._t('disk'))}: ${esc((disk.attributes.warnings || []).join(', '))}</div>` : ''}
        ${predHtml}
        ${jobsHtml}
        ${actions.length ? `<div class="actions">${actions.join('')}</div>` : ''}
      </ha-card>`;
  }

  _click(e) {
    const b = e.target.closest('button');
    if (!b || !this._hass) return;
    if (b.dataset.press) this._hass.callService('button', 'press', { entity_id: b.dataset.press });
    if (b.dataset.keep) this._hass.callService('number', 'set_value', { entity_id: b.dataset.keep, value: 2 });
  }
}

// Visual editor: pick the server (any entity of its device), an optional name and whether jobs are shown.
const EDITOR_LABELS = {
  en: { entity: 'Server (any of its entities)', name: 'Name (optional)', show_jobs: 'Show jobs' },
  de: { entity: 'Server (eine seiner Entitäten)', name: 'Name (optional)', show_jobs: 'Jobs anzeigen' },
};

class WakeOnDemandCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { show_jobs: true, ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._form) this._form.hass = hass;
    else this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement('ha-form');
      this._form.computeLabel = (s) => {
        const lang = (this._hass?.locale?.language || 'en').slice(0, 2);
        return (EDITOR_LABELS[lang] || EDITOR_LABELS.en)[s.name] || s.name;
      };
      this._form.addEventListener('value-changed', (e) => {
        const config = { ...this._config, ...e.detail.value };
        if (!config.name) delete config.name;
        this._config = config;
        this.dispatchEvent(new CustomEvent('config-changed', { detail: { config }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    this._form.schema = [
      { name: 'entity', required: true, selector: { entity: { integration: DOMAIN } } },
      { name: 'name', selector: { text: {} } },
      { name: 'show_jobs', selector: { boolean: {} } },
    ];
    this._form.data = this._config;
  }
}

if (!customElements.get('wake-on-demand-card-editor')) customElements.define('wake-on-demand-card-editor', WakeOnDemandCardEditor);

if (!customElements.get('wake-on-demand-card')) {
  customElements.define('wake-on-demand-card', WakeOnDemandCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: 'wake-on-demand-card', name: 'Wake on Demand',
    description: 'Status, boot progress, jobs and costs of one server', preview: true });
}
