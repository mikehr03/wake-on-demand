# Changelog

All notable changes to wake-on-demand. New options are always off until you configure them.

## 1.8.0 – 2026-12-30

Only the Home Assistant integration changes. Existing cards keep working.

- **New dashboard card** in the design of the dashboard: a drawn server that glows in the color of its state, power draw, boot countdown, time until auto-sleep, and the last 24 hours with power and status. Tabs for jobs and for the automation switches.
- **Four views** (`view`: full, status, history, compact) and dark, light or automatic colors (`theme`).
- **Easier to add**: the first server is filled in, the editor lists what it found and what is missing, and Home Assistant 2026.6 and later suggests the card when you pick an entity of a server.
- **Safer and clearer buttons**: sleep asks once more, keep awake offers 1, 2, 4 or 8 hours, a pressed button is dimmed until the service has answered, and errors show up in the card.
- Browsers load a changed card right after an update instead of keeping the old one.
- All dashboard screenshots in the README and the docs are retaken.

## 1.7.0 – 2026-12-26

Drop-in update for 1.6: no new dependencies, no config changes. Only the look and the handling of the web pages change.

### New look

- **Dashboard in the same design as the Sensery web interface**: teal glow, glass cards, tiles with icons, a page title with the state of every server, and a floating navigation at the bottom that works with the thumb on a phone. Waiting page, family page and app icon match.
- **Dark by default.** Light and "Auto" (follows the device) are in the menu (•••) in the header. A choice you made before is kept.
- **DE/EN switch** directly in the header and on the login page.
- **Save bar only when needed**: it shows how many settings you changed, changed fields show their previous value, and leaving the settings with unsaved changes asks first.
- Fixed on phones: port numbers and "Wake now" no longer break into two lines.
- New screenshots in the README and the docs, with phone and light mode.
- On phones the servers come before the statistics, and wide tables scroll sideways.

## 1.6.1 – 2026-12-24

Only the Home Assistant integration changes, the service is the same as 1.6.0.

- **Clear about the Docker service**: the setup dialog says that the integration only connects to the service, which runs separately with Docker, and links the installation guide. The error for an unreachable address asks whether the container is running.
- **Own page in the Marketplace**: `README.en.md` and `README.de.md` are shown in Home Assistant instead of the README, in versions that support translated READMEs. Other versions and languages show the README as before.
- Ready for the HACS default store: category and connectivity in the manifest, no `strings.json`, and the HACS check runs without ignored checks.

## 1.6.0 – 2026-12-24

Drop-in update for 1.5: no new dependencies, no changes to existing options.

### Fewer false wakes, cheaper jobs, more insight

- **Quarantine for false wakes** (`forward_auth.quarantine: {after: 3, days: 7, hours: 24}`, off by default): a client (IP + app) with that many false wakes may not wake the server for a while. It just sees the sleeping server. The overview lists blocked clients with a "Release" button; notification `quarantine`.
- **Cost per device**: the wake ledger now also adds up wakes, false wakes, energy and cost per client. Name your devices with `forward_auth.client_names: {192.168.10.21: Apple TV}`.
- **Cheapest hour for jobs** (`cheapest: {window: "00:00-06:00", hours: 2}` on a job): runs in the cheapest stretch of the window, from the price forecast in the attributes of `energy.price_sensor` (Nord Pool, EPEX Spot, Tibber, Energi Data Service …). Without prices it starts at the window's beginning.
- **Buttons in ntfy notifications** (`notifications.actions: {url, token}`): keep awake for 2 hours and sleep now on wake/up/not sleeping, cancel on the new `job_started` notification, run again on `job_failed`.
- **Family page** (`family_page:`): a plain status page at `/family` without login, only from your own networks – awake, starting or asleep, and a "Wake" button.
- **Disk check after a wake** (`smart:` per server): reads SMART over the SSH login of the sleep settings, at most every 12 hours, and warns (`disk_warning`) when a disk fails its self-assessment, gets bad sectors, is worn out or hot. Shown on the overview, in `/v1/state`, the HACS integration (binary sensor "Disk problem"), MQTT and Prometheus.
- **Config backup to Git** (`config_backup: {repo, token}`): every saved change becomes a commit in a GitHub, Gitea or Forgejo repository, secrets masked unless `secrets: true`. "Back up now" in the settings.
- **More Prometheus metrics**: energy, cost and false wakes per server, job runs, running jobs and their last duration, quarantined clients, disk health and temperature. The Grafana dashboard has panels for them.

### Smarter waking and jobs

- **Job templates** (Settings → Jobs → "Add from template"): night import, offsite backup, update window and ZFS scrub in the cheapest hours, inserted for the chosen server with placeholders to fill in.
- **Job chains** (`then: [offsite_backup]` on a job): after a run without errors the next jobs start, e.g. first the import, then the backup. Loops and unknown jobs are refused.
- **Sleep prediction** (`predict:` per server): learns from the used wakes of the last weeks (false wakes don't count) when a server is usually needed. It wakes it `lead_minutes` before the usual time and, with `early_sleep_minutes`, lets it sleep sooner when it is usually not needed. Overview line "Usually needed", heatmap "Usage pattern" under Statistics, sensor "Predicted use" in the HACS integration.
- **Wake on a DNS lookup** (`dns_prewake:`): reads the AdGuard Home query log and starts the server as soon as a device resolves the hostname of a service – a few seconds earlier than the first request. Quiet hours, UPS, wake limit and quarantine apply; these wakes are judged by the ledger like requests. "Test connection" in the settings.
- **Lovelace card** `custom:wake-on-demand-card`: status, boot progress, power and cost, disk warning, prediction, jobs with run/cancel and wake/sleep/keep-awake buttons for one server. The HACS integration loads it itself.

### Polish

- **Self-check covers more**: reads the DNS query log (AdGuard Home or Pi-hole) and counts matching lookups, checks that the Git backup token may write (and warns about a public repo with `secrets: true`), runs `smartctl --version` on awake servers with `smart:` (hints for a missing tool or a sudo password), and checks the ntfy buttons: URL reachable and token with permission `control`.
- **Connected plugins and instances**: the overview lists every Zoraxy plugin and second instance that talked to this one, with type, plugin version, last contact and last wake request. The Zoraxy plugin identifies itself with its User-Agent.
- **Pi-hole 6** as a second source for wake on a DNS lookup (`dns_prewake: {type: pihole, url, password}`, the app password works). Sessions are reused and renewed when they expire.
- **Prediction in Home Assistant over MQTT**: sensor "Predicted use" (timestamp) with the share and the usual times as attributes, like in the HACS integration.
- **Usual times read better**: days with the same hours are merged, "Mo–Fr 20–21" instead of five entries.
- **Early sleep explains itself**: an auto-sleep that came sooner because of the prediction says "usually not needed now" in the history.
- **Job template "Scan the Jellyfin library"**: wake, ask Jellyfin to scan, wait 15 minutes, sleep. Chain it after the night import with `then: [jellyfin_scan]`.
- **Visual editor for the Lovelace card**: server, name and "show jobs" can be picked in the card dialog, no YAML needed.
- **Progress on the family page**: a progress bar from the typical boot time while a server starts ("takes longer than usual" when it is late, a running bar when the time is not known yet) and "Ready!" once it is up.

### Look and documentation

- New icon and banner. Home Assistant shows the icon for the HACS integration (Home Assistant 2026.3 or newer).
- The README is short now; the details moved to `docs/`, sorted by topic.

### Zoraxy plugin

- **Container mode** in [zoraxy-wake-on-demand](https://github.com/mikehr03/zoraxy-wake-on-demand): set `wake_on_demand: {url, token, server, instance}` in the plugin and it asks this container (`/peer/wake`, token permission `peer`) instead of sending magic packets itself – one history, one cooldown, quiet hours and quarantine apply, and Zoraxy no longer has to be in the server's VLAN. If the container is unreachable and the plugin has `server.mac`, it sends the magic packet itself (`fallback: false` turns that off). Released separately in the plugin repository.

### Fixed

- The self-check no longer reads the whole Home Assistant state list (it can be many MB on large installations and was reported as "not reachable"): it asks `/api/` and then each entity on its own.

## 1.5.0 – 2026-12-20

### Two instances and integrations

- **Two instances, one history** (`primary:`): a second wake-on-demand (e.g. next to the DMZ proxy) asks the leading one to wake – one cooldown, one history, no double wakes. Activity is reported back so auto-sleep sees it; sleeping, schedules, calendar, backups, presence, UPS and reports only run on the leading instance. Falls back to waking on its own when the leading one is down.
- **API tokens with permissions** (`api_tokens:`, Settings → API tokens): create, show once, revoke; scopes `status`, `wake`, `metrics`, `control`, `hook`, `relay`, `peer`. The old `api_token` keeps working.
- **Integration API**: `GET /v1/state`, `POST /v1/server/<key>/wake|sleep|keep-awake|switch` – used by the new Home Assistant integration.
- **Webhook** `POST /hook/wake/<server>` for Sonarr, Radarr and scripts; new busy checks `sonarr` and `radarr` (queue).
- **Home Assistant integration for HACS** (`custom_components/wake_on_demand`): set up in the UI with URL and token, one device per server with status, last wake, boot time, timers, power and cost, buttons wake/sleep, switches, keep-awake and the actions `wake_on_demand.wake`, `.sleep`, `.keep_awake`. Works without MQTT; asks for a new token when the old one is revoked.
- **Assist sentences** for Home Assistant (`docs/homeassistant/assist/`, German and English).

### Wake ledger and jobs

- **Cost per wake**: every wake now records how long the server stayed up, the energy (with a power sensor) and the cost until it slept again, and how many real requests followed. Shown in the history, in the new "Wake ledger" card under Statistics (per week: wakes, false wakes, kWh, cost, Wh per wake), in `/v1/state`, MQTT and the HACS integration.
- **False wake detection**: a wake by a request that is followed by at most `forward_auth.false_wake_requests` (default 3, 0 = off) real requests, or only the same path again, is marked as a false wake – typically an app checking `/System/Info/Public` at night. The overview suggests an ignore rule for the path or app with one click; the weekly report counts them.
- **Jobs** (`jobs:`, Settings → Jobs): fixed steps for one server, e.g. the night import – wake, check the mount over SSH, let SABnzbd post-process (`resume_pp`), wait until SABnzbd, Sonarr and Radarr are idle, pause post-processing, sleep. Steps `wake`, `sleep`, `command`, `http`, `sabnzbd`, `homeassistant`, `wait`, `wait_idle`; optional steps; `on_error: sleep`. Run from the overview ("Run now", progress, log, cancel), Home Assistant (status sensor, run and cancel buttons via MQTT and HACS), `POST /v1/job/<job>/run|cancel` or on a schedule. Auto-sleep waits while a job runs. Notifications `job_done` / `job_failed`.
- **SABnzbd busy check** (`type: sabnzbd`): downloads and post-processing keep the server awake.

### Dashboard

- **Backup** of config and history as one file, and restore.
- **Update hint** when a newer release is on GitHub (`update_check: true`).
- **Suggested scheduled wakes** from the wakes of the last 4 weeks, added with one click.
- **Waiting page**: progress and remaining time from the median boot time, own title, text and logo.
- **Notes on days**, shown in the day timeline and as markers in the daily charts.
- **Rights per server** for SSO groups (`dashboard.group_servers`).
- **Passkey login** (Face ID, Touch ID, Windows Hello, security keys); new dependency `webauthn`.

- **Exceptions to quiet hours** (`quiet_hours_except`, per server or under `forward_auth`): requests through the internal proxy or from your own networks still wake the server, so quiet hours only apply from outside. Editable in the server form and under Settings → Proxy names.

## 1.4.0 – 2026-12-17

First release after 1.1; it contains the work developed as 1.2, 1.3 and 1.4 (1.2 and 1.3 were never released on their own). Drop-in update for 1.1.

### Sleep, schedules and Home Assistant

- **Put servers to sleep** via SSH, a webhook or Home Assistant – "Sleep now" in the dashboard, **auto-sleep** after a configurable idle time, **keep awake** button (1/3/8 h or until switched off)
- **Scheduled wakes**, e.g. `mon-fri 18:00`
- **Flexible quiet hours** – several windows with days (`mon-fri 23:00-06:00`, `sat,sun …`, `weekend`, `werktags`)
- **HTTP health check** per service (`health_path: /health`) – no more short 502 errors while Jellyfin starts
- **Server dependencies** – wake the NAS before the media server, keep it up while the media server is
- **"Not sleeping" warning** after N hours awake

#### Home Assistant

- **MQTT discovery**: every server becomes a device with sensors (awake, status, last wake, boot time, idle time, next scheduled wake …), buttons (wake, sleep), switches (auto-sleep, scheduled wake, quiet hours), a keep-awake number and an event entity for automations
- **Home Assistant as wake/sleep backend** (smart plug, WoL switch, scripts)

#### Statistics

- New **Statistics** tab: wakes per day, awake hours, boot time per wake, weekday × hour heatmap, wake triggers, suppressed polling – also as tables
- **History retention** by days and maximum size

#### Also new

- **Install the dashboard as an app** on your phone (PWA, needs HTTPS)
- **SSO login** through Authelia or Authentik (trusted header, only from your proxy)
- New notifications: server sent to sleep, sleep failed, server not sleeping
- Image now contains `openssh-client`; new dependency `paho-mqtt`

### Energy, calendar, presence and smarter auto-sleep

- **Busy check before sleeping** – auto-sleep first asks Jellyfin (playback, library scans), a command over SSH (`pgrep rsync`) or a Home Assistant entity, and waits 5 minutes if the server is still busy
- **Energy and costs** from a Home Assistant power sensor: kWh per day, costs and how much sleeping saves compared with running around the clock; optionally "awake" by watts (`awake_above_watts`)
- **Calendar** – wake before events of a Home Assistant calendar and stay awake until they end
- **Presence** – shorter idle time while nobody is home, wake when the first person comes home
- **Backup windows** – wake at the start, never sleep during the window, sleep again afterwards
- **Wake across VLANs** – a second instance in the server's network relays the magic packet (`/relay/wake`, token required)

#### Statistics

- **Statistics over years**: daily summaries survive pruning of the detailed history
- **Who wakes the servers** – ranking by client and app (Jellyfin Android, Infuse, Swiftfin, browsers …)
- **Weekly / monthly report** via your notification targets
- **Slow boot warning** when a wake takes much longer than usual (`boot_warning.factor`)
- **CSV export** of daily values and all events
- **More Prometheus metrics** and a ready Grafana dashboard (`docs/grafana/`)

#### Home Assistant

- New MQTT entities: energy today, cost today, "kept awake by", someone home; new events `slow_boot`, `busy`, plus a hub event entity (`report`, `someone_home`, `nobody_home`)
- **Blueprints**: wake when the TV turns on, keep awake while something is on, notify on events – plus a dashboard card (`docs/homeassistant/`)

#### Dashboard

- **Roles** with SSO: `DASHBOARD_ADMIN_GROUPS` – everyone else can view, wake, keep awake and put to sleep, but not change settings or see logs and client IPs
- **Config history**: the last 50 versions, diff against the current file (secrets masked) and one-click restore
- Settings form for all new options (server → "Energy & automation", "Energy, reports & warnings", "Presence")

### Self-check, safety nets and a live dashboard

#### Diagnosis

- **Self-check** (Settings → Self-check): config and history writable, time zone, the address the magic packet leaves from (with a hint when the container is not in the server's network), SSH client and keys, every Home Assistant entity in the config, MQTT, services and the image version
- **Test the sleep method** without sleeping: SSH login runs `true` instead of the sleep command, webhooks are only checked for reachability, Home Assistant entities/services are looked up but not called

#### Safety

- **Emergency power cycle** – when a wake times out, switch the smart plug off and on and wake again (`power_cycle`, at most `max_per_day`, never on battery)
- **UPS protection** – while the UPS runs on battery no server is woken; after `delay_minutes` the servers go to sleep (`ups`, works with NUT status `OB` / `OB DISCHRG` or a binary sensor)
- **Wake limit per client** – `forward_auth.wake_limit_per_day`: an app that keeps waking the servers is stopped after N wakes in 24 h; the overview names it and offers "Ignore UA"
- **Audit log** – who woke, put to sleep, kept awake, switched or changed settings – from the dashboard (SSO user or "admin") and from Home Assistant

#### Statistics

- **Day timeline** – per day, when each server was awake, with every wake (who and which app), sleep and warning
- **Boot time trend** – monthly average boot time and timeout rate per server, from the daily summaries
- **Dynamic electricity price** – `energy.price_sensor` (Tibber, aWATTar, Octopus …) prices each 30 s sample at the current tariff; the fixed price stays the fallback. Cost tiles, reports and the CSV export use it

#### Dashboard and integrations

- **Live updates** via Server-Sent Events (`/api/stream`): wakes, sleeps and power changes appear at once; falls back to polling every 5 s. The dot next to the name shows "live"
- Notifications `on_power_cycle` and `on_ups`
- MQTT: binary sensor "UPS on battery", hub events `on_battery` / `power_back`, server event `power_cycle`, cost sensor also with a price sensor
- Prometheus: `wake_on_demand_on_battery`, `wake_on_demand_price_per_kwh`
- The Docker image knows its version (`WAKE_VERSION`, set by the release workflow)

### Fixes

- Clicking the 7/30/90 day buttons in the statistics could leave the settings tab blank afterwards
- "Test" in the server form failed for a server without services

## 1.1.0 – 2026-12-15

### New: web dashboard

wake-on-demand now has a web dashboard on port `8081` – no more terminal for day-to-day use.

- **Overview** – status per server and service, last wake and boot time, "Wake now" buttons, top wake triggers with one-click ignore rules
- **History** – wakes, suppressed requests, unknown hosts and config changes (SQLite, 90 days)
- **Logs** – live log view with filter
- **Settings** – form editor and YAML view, validated and applied without restart, config export/import
- English/German and light/dark/auto theme

### Also new

- **Multiple servers** per instance (`servers:` layout)
- **Waiting page** for browsers while the server boots (`forward_auth.waiting_page`)
- **Quiet hours** per server (`quiet_hours: "01:00-07:00"`)
- **Notifications** via ntfy, Gotify, Discord or webhook (e.g. Home Assistant)
- **Test button** per server (magic packet + port check)
- **Proxy names** in the history (`proxies:`)
- **Prometheus metrics** at `/metrics`

## 1.0.1 – 2026-12-03

### Fixed

- Docker image: the container user now has a home directory. With gunicorn 27 the log showed `Control server error: Permission denied: '/home/wake'` at startup (harmless, but noisy).

## 1.0.0 – 2026-12-03

First public release of **wake-on-demand** – wake a sleeping server via Wake-on-LAN as soon as someone opens one of its services through your reverse proxy (forward-auth).

### Highlights

- Forward-auth endpoint for Zoraxy, Traefik, Caddy, nginx, …
- One wake for many requests: concurrent requests share a single wake and wait in parallel, with a cooldown against packet spam
- Ignore rules for background polling (path prefixes / User-Agents)
- Short "is up" cache, no extra TCP probe per request
- No internal IPs or hostnames in responses
- Optional token for `/check/<service>` and `/status`
- Runs as non-root
