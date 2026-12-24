<p align="center">
  <img src="docs/brand/banner.png" alt="wake-on-demand by Mike Ehrenberg: Wake-on-LAN for your reverse proxy" width="100%">
</p>

[![CI](https://github.com/mikehr03/wake-on-demand/actions/workflows/ci.yml/badge.svg)](https://github.com/mikehr03/wake-on-demand/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mikehr03/wake-on-demand)](https://github.com/mikehr03/wake-on-demand/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Wake a sleeping server **automatically when someone opens one of its services** – no
manual Wake-on-LAN, no always-on power bill.

`wake-on-demand` is a tiny forward-auth endpoint for your reverse proxy
(Zoraxy, Traefik, Caddy, nginx, …). Before each request the proxy asks it whether the
request may pass:

- **Service is up** → passes immediately.
- **Service is down** → a Wake-on-LAN magic packet is sent and the request is held until
  the service answers, then passes through. The user just sees a slower first load.

```
Browser ──► Reverse proxy ──forward-auth──► wake-on-demand ──WoL──► sleeping server
                 │                               │  polls port until up
                 └──────────── proxied request ──┴──────────────► service (e.g. Jellyfin)
```

I use it to keep my storage/media server in S3 sleep most of the day while Jellyfin and
Seerr stay reachable from anywhere.

It comes with a **web dashboard** for status, history, statistics, logs and settings – no
more terminal for day-to-day use. Since 1.4 it can also **put servers back to sleep**, talks
to **Home Assistant** (MQTT discovery, energy, presence, calendar, UPS) and checks its own
setup. What changed in each version: [CHANGELOG.md](CHANGELOG.md).

| Overview | Overview (dark, German) |
|---|---|
| ![Dashboard overview](docs/screenshots/overview.png) | ![Dashboard overview in dark mode, German](docs/screenshots/overview-dark-de.png) |
| **Settings** | **Waiting page** |
| ![Settings editor](docs/screenshots/settings.png) | ![Waiting page shown while the server boots](docs/screenshots/waiting-page.png) |
| **Statistics** | **Sleep, schedule & power settings** |
| ![Statistics with wakes per day, awake hours, boot times and a weekday/hour heatmap](docs/screenshots/statistics.png) | ![Server settings with quiet hours, scheduled wake, auto-sleep and dependencies](docs/screenshots/settings-power.png) |
| **Day timeline** | **Self-check** |
| ![Timeline of one day: when each server was awake, every wake, sleep and warning](docs/screenshots/timeline.png) | ![Self-check of files, network path, SSH key, Home Assistant entities and services](docs/screenshots/self-check.png) |

> **Using Zoraxy?** There is also a native plugin:
> **[zoraxy-wake-on-demand](https://github.com/mikehr03/zoraxy-wake-on-demand)** – no extra
> container, configured in the Zoraxy UI. It only works if Zoraxy and the server are in the
> same network/VLAN (see below).

## Network requirement: where to run it

Wake-on-LAN is a **broadcast**, and broadcasts don't cross routers or VLANs. Run
`wake-on-demand` in the **same network/VLAN as the sleeping server** – the reverse proxy can
live anywhere, it only needs to reach wake-on-demand over HTTP.

| Setup | Use |
|---|---|
| Reverse proxy in a DMZ / other VLAN than the server | ✅ this service, running in the server's VLAN |
| Zoraxy and server in the same network | ✅ either – the [Zoraxy plugin](https://github.com/mikehr03/zoraxy-wake-on-demand) is simpler |
| Any other reverse proxy (Traefik, Caddy, nginx, …) | ✅ this service |

## Features

- Wake on first request, wait until the target port answers (configurable timeout)
- **One wake for many requests** – concurrent requests share a single wake and wait in
  parallel; a cooldown prevents packet spam
- **Ignore rules** for background polling (path prefixes / User-Agents) so apps don't keep
  waking the server
- Short "is up" cache, so normal traffic doesn't cost an extra TCP probe per request
- No internal details (IPs, hostnames) in responses that could reach the internet
- **Multiple servers** – each with its own MAC/IP, timeouts and services
- **Web dashboard** – live status, wake history, live logs and a settings editor (no restart
  needed), "Wake now" buttons and one-click ignore rules for apps that keep waking the server;
  English/German, light/dark/auto theme
- **Waiting page** for browsers while the server boots, **quiet hours**, **notifications**
  (ntfy, Gotify, Discord, webhook) and **Prometheus metrics**
- **Puts servers back to sleep** (optional) – after a configurable idle time, via SSH,
  a webhook or Home Assistant; "keep awake" button for movie night
- **Scheduled wakes** (e.g. weekdays 18:00), **flexible quiet hours** (weekdays/weekend,
  several windows), **server dependencies** (wake the NAS before the media server)
- **HTTP health checks** – a service only counts as up when e.g. `/health` answers, so no
  more short 502s while Jellyfin is still starting
- **Home Assistant** – full MQTT discovery (sensors, buttons, switches, events), and Home
  Assistant as wake/sleep backend (smart plug, WoL switch, scripts)
- **Statistics** – wakes per day, awake hours, boot times, when wakes happen; retention by
  days and size; **"not sleeping" warning**
- **Energy and costs** from a Home Assistant power sensor (fixed or dynamic price), savings
  compared with running around the clock
- **Smarter auto-sleep** – busy checks (Jellyfin playback, a command, an HA entity), calendar
  events, presence, backup windows
- **Safety nets** – UPS protection (no wakes on battery, sleep after a delay), emergency power
  cycle through a smart plug, wake limit per client
- **Statistics over years** – daily summaries, day timeline, boot time trend, who wakes the
  servers, weekly/monthly reports, CSV export, Grafana dashboard
- **Self-check** of the whole setup, sleep method test, **audit log**, **live updates**,
  config history with diff and restore
- **Installable as an app** on phones (PWA), **SSO login** through Authelia or Authentik with
  admin/user roles
- **Two instances, one history** – a second instance (e.g. next to a DMZ proxy) lets the
  leading one wake, so there are no double wakes or double statistics
- **API tokens** with permissions, an **integration API** (`/v1/…`) and a **webhook** for
  Sonarr/Radarr; **Home Assistant integration for HACS** (see `custom_components/`)
- **Backup download** and restore, **update hint**, **suggested scheduled wakes** from your
  usage, **notes on days** in the charts, **rights per server** for SSO groups, **passkey
  login** (Face ID, Touch ID, Windows Hello), **Assist sentences** for Home Assistant
- Optional token for the manual `/check/<service>` and `/status` endpoints
- Docker image runs as non-root

## Quick start (Docker)

Prebuilt images for **amd64** and **arm64** (e.g. Raspberry Pi) are published to
GitHub Container Registry:

```bash
mkdir wake-on-demand && cd wake-on-demand
curl -O https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/docker-compose.yml
curl -o config.yaml https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/config.example.yaml
# edit docker-compose.yml: DASHBOARD_PASSWORD, TZ
# edit config.yaml: MAC, IP, services, hostnames (or later in the dashboard)
docker compose up -d
```

Or directly:

```bash
docker run -d --name wake-on-demand --network host --restart unless-stopped \
  -e DASHBOARD_PASSWORD=change-me -e TZ=Europe/Berlin \
  -v "$PWD/config.yaml:/config/config.yaml" -v "$PWD/data:/data" \
  ghcr.io/mikehr03/wake-on-demand:1
```

Image tags: `1` (latest 1.x, recommended), `1.6`, `1.6.0`, `latest`.

`--network host` is required so the broadcast reaches your LAN. The forward-auth API listens
on port `8080`, the dashboard on port `8081`.

To build it yourself instead: `git clone` this repo and use `build: .` in the compose file.

### Upgrading from 1.5 to 1.6

Drop-in update: no new dependencies, no database changes, and nothing changes until you use
the new options (quarantine, sleep prediction, wake on a DNS lookup, family page, disk check,
config backup …, see "New in 1.6"). Update the Home Assistant integration in HACS as well: it
brings the Lovelace card with its visual editor and the sensor "Predicted use". After the
update reload the browser once (or clear the cache of the installed app) so the dashboard
loads the new version. Then run **Settings → Self-check**; it now also tests the DNS query
log, the Git backup token, smartctl on awake servers and the ntfy buttons.

### Upgrading from 1.4 to 1.5

Drop-in update: nothing changes until you use the new options. New dependency in the image:
`webauthn` (passkeys). If you already use `WAKE_API_TOKEN`, it keeps working and may do
everything; new tokens under Settings → API tokens can do less. Note: as soon as any token
is configured, `/status`, `/check` and `/metrics` need one (as before with `api_token`).
The history database gets five new columns for the wake ledger on the first start (automatic,
older wakes simply have no values). False wake detection is on with a limit of 3 requests;
set `forward_auth.false_wake_requests: 0` to turn it off. The Home Assistant integration
(HACS) is optional and can run next to the MQTT discovery, but then every entity exists twice.

### Upgrading from 1.1 to 1.4

1.4 is the next release after 1.1 and a drop-in update: your `config.yaml` keeps working and
nothing changes until you turn on the new options.

1. `docker compose pull && docker compose up -d` (the `:1` tag picks it up).
2. Make sure `TZ` is set (quiet hours, schedules, timeline) and `/data` is mounted writable
   (history, statistics, audit log, config versions).
3. Optional: mount an SSH key for "sleep via SSH" (see `docker-compose.yml`) and set
   `HASS_TOKEN` / `MQTT_PASSWORD` for Home Assistant.
4. Open **Settings → Self-check** in the dashboard – it lists anything that is missing.

New in the image: `openssh-client` (for "sleep via SSH") and `paho-mqtt`.

### Upgrading from 1.0

1.1 is a drop-in update: your existing `config.yaml` (single `server:` layout) keeps working
unchanged. To get the dashboard, adjust your compose file:

```yaml
    environment:
      - DASHBOARD_PASSWORD=change-me   # enables the dashboard on port 8081
      - TZ=Europe/Berlin               # for quiet hours
    volumes:
      - ./config.yaml:/config/config.yaml   # remove ":ro" so the dashboard can save
      - ./data:/data                        # new: wake history (SQLite)
```

Then `docker compose pull && docker compose up -d`.

- The first time you **save in the dashboard**, `config.yaml` is rewritten in the new
  `servers:` layout. Comments are not kept, the previous file stays next to it as
  `config.yaml.bak`. If you want to keep your comments, edit in the YAML view instead.
- Reverse proxy in a DMZ? Allow it to reach port **8080** only, never **8081**.
- Without `DASHBOARD_PASSWORD` the dashboard stays off. The browser waiting page is on by
  default; set `forward_auth.waiting_page: false` to keep the 1.0 behaviour.

### Without Docker (systemd)

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
WAKE_CONFIG=/opt/wake-on-demand/config.yaml DASHBOARD_PASSWORD=change-me DASHBOARD_PORT=8081 \
  venv/bin/gunicorn --config gunicorn.conf.py "app:create_app()"
```

Keep **one worker** (`-w 1`) and scale with threads – the wake cooldown lives in memory.

## Web dashboard

Open `http://<host>:8081` and sign in with `DASHBOARD_PASSWORD`. Without that variable the
dashboard is disabled.

The dashboard is available in English and German (browser language by default) and has a
light, dark and automatic theme; both are switchable in the header and remembered per browser.

- **Overview** – every server and service (awake/asleep), last wake and how long the boot
  took, cooldown, "Wake now" buttons, and the requests that woke a server most often. Apps
  that poll in the background show up there; one click adds their path or User-Agent to the
  ignore rules.
- **History** – wakes (with host, path, User-Agent, client and which proxy asked),
  suppressed requests, unknown hosts, sleeps, on/off records, warnings, config changes and the
  audit log (who did what). Stored in SQLite under `/data` (90 days by default, adjustable).
- **Statistics** – day timeline, charts for wakes, awake time, boot times and energy, boot
  time trend, who wakes the servers, CSV export (see below).
- **Logs** – live log view with filter, instead of `docker logs -f`.
- **Settings** – servers, services, hostnames, timeouts and ignore rules as a form. Saving
  validates the config, writes `config.yaml` (previous version kept as `config.yaml.bak`)
  and applies it immediately. Comments in `config.yaml` are not kept when the dashboard
  saves it. Mount the file with `:ro` to make it read-only in the dashboard. The YAML view
  keeps earlier versions; **Self-check** tests the whole setup.

### Extras

- **Waiting page for browsers** – a page load in a browser gets a "waking up…" page right
  away that reloads itself until the service is up, instead of a blank tab that spins for
  minutes (and may hit the proxy's timeout). Apps and API calls are still held as before.
  Needs a proxy that passes the forward-auth response body on non-2xx answers (Zoraxy,
  Traefik, Caddy and nginx `auth_request` with an error page do). Turn it off with
  `forward_auth.waiting_page: false`.
- **Quiet hours** – `quiet_hours: "01:00-07:00"` per server: no automatic wakes in that
  window (container time, set `TZ`), "Wake now" still works. Several windows and days are
  possible, see below.
- **Exceptions to quiet hours** – make quiet hours apply only from outside:
  `quiet_hours_except: {proxies: ["Internal Zoraxy"], clients: [192.168.0.0/16]}` per server,
  or under `forward_auth` for all servers. Requests through a listed proxy (IP, network or a
  name from `proxies:`) or from a listed client network still wake the server. Client IPs
  come from `X-Forwarded-For` / `X-Real-IP`, so only use `clients` if your proxy sets that
  header itself; matching the proxy is the safer choice.
- **Notifications** – ntfy, Gotify, Discord or any JSON webhook (e.g. Home Assistant) on
  wake started / server up / timeout / unknown host, with a test button.
- **Proxy names** – `proxies: {"10.0.20.2": "DMZ Zoraxy"}` so the history shows which proxy
  asked.
- **Test button** per server – sends one magic packet and checks the service ports before
  you save.
- **YAML view** – edit the file directly (comments are kept), export and import it.
- **Prometheus** – `GET /metrics` on the API port (token-protected like `/status`, also as
  `Authorization: Bearer <token>`).

### Sleep, schedules and Home Assistant

Everything in this section is **off until you configure it** for a server.

- **Flexible quiet hours** – one window per line, with optional days:
  `mon-fri 23:00-06:00`, `sat,sun 01:00-09:00`, `weekdays`, `weekend` (German day names
  work too: `werktags 22:00-06:00`, `mo-fr`). A window that runs past midnight belongs to
  the day it starts on. A single `"01:00-07:00"` keeps working.
- **HTTP health check** – `health_path: /health` on a service: it only counts as up when
  that path answers with a status below 400 (Jellyfin answers 503 while it starts – that is
  where the short 502 errors came from). `health_https: true` for HTTPS ports
  (certificates are not checked).
- **Put to sleep** – `sleep:` per server, one of
  - `method: ssh` – runs `command` (default `systemctl suspend`) as `user` on the server.
    Mount a private key into the container (e.g. `./id_ed25519:/config/id_ed25519:ro`) and
    put its public key into the server's `authorized_keys`, ideally restricted to that one
    command. Host keys are remembered in `/data/known_hosts`.
  - `method: webhook` – POSTs `{"action": "sleep"}` to `url` (optional bearer `token`).
  - `method: homeassistant` – calls a Home Assistant service, e.g.
    `service: script.turn_on`, `entity_id: script.big_sleep`.
- **Auto-sleep** – `auto_sleep: {idle_minutes: 60}` puts the server to sleep after that long
  without a request through the proxy. Requests matching the ignore rules don't count, so
  background polling doesn't keep it awake. Never while requests are waiting, while "keep
  awake" is on, or while a server that depends on it is awake. Only traffic through the
  proxy is seen – a LAN client talking to the server directly (SMB, SSH) is not.
- **Keep awake** – button in the overview (1/3/8 hours or until switched off), also in Home
  Assistant.
- **Scheduled wake** – `wake_schedule: ["mon-fri 18:00", "sat,sun 10:00"]`. The server then
  gets the full idle time before auto-sleep may act.
- **"Not sleeping" warning** – `awake_warning_hours: 6` sends a notification (and shows a
  badge) when a server has been up longer than that, at most once per period.
- **Dependencies** – `depends_on: [nas]` wakes the NAS first and waits until it answers;
  auto-sleep leaves the NAS on while the media server is up.
- **Home Assistant as wake backend** – `wake_method: homeassistant` (or `both`) with
  `ha_wake: {service: switch.turn_on, entity_id: switch.big_wol}` – e.g. a smart plug for
  machines without Wake-on-LAN. Needs `homeassistant: {url, token}` (token: a long-lived
  access token from your HA profile; or the `HASS_TOKEN` variable).
- **Home Assistant via MQTT** – `mqtt: {host: 192.168.1.20, username: …, password: …}` (or
  `MQTT_PASSWORD`). With MQTT discovery every server appears as a device with: awake,
  waking, quiet hours active, status, last wake, last wake trigger, awake since, idle for,
  auto-sleep in, last/average boot time, wakes 24 h/7 days, next scheduled wake, kept awake
  until; buttons **Wake** and **Sleep**; switches **Auto-sleep**, **Scheduled wake**,
  **Quiet hours**; number **Keep awake (hours)**; an **event** entity
  (`wake`, `ready`, `timeout`, `sleep`, `sleep_failed`, `awake_long`, `power_up`,
  `power_down`) for automations; and a "reachable" sensor per service. A hub device shows
  totals. Topics are listed in [`mqtt_ha.py`](mqtt_ha.py).
- **Statistics tab** – wakes per day, awake hours per day and server, boot time per wake,
  a weekday × hour heatmap, wake triggers and suppressed polling; each chart also as a
  table. **History storage**: `history: {retention_days: 90, max_size_mb: 50}`; when the
  size limit is hit, background polling and on/off records are deleted before wakes.
- **Install as an app** – open the dashboard on your phone and "Add to Home Screen".
  Browsers only offer this over HTTPS (or `localhost`), so put the dashboard behind your
  internal reverse proxy with a certificate.

### Energy, calendar, presence and more

Again: everything is **off until configured**.

- **Busy check before sleeping** – auto-sleep first asks the server whether it is still
  doing something, and tries again 5 minutes later if so (a failing check counts as busy):
  ```yaml
      busy_checks:
        - type: jellyfin                 # playback (also paused) and running tasks (library scan)
          url: http://192.168.7.10:8096
          api_key: "…"                   # Jellyfin → Dashboard → API keys
          # include_paused: false
        - type: command                  # over the SSH sleep settings; exit code 0 = busy
          command: "pgrep -x rsync || pgrep -x borg"
        - type: homeassistant            # entity in this state = busy
          entity_id: binary_sensor.nas_backup
          state: "on"
  ```
- **Energy and costs** – `power_sensor: sensor.big_power` (a power sensor in Home
  Assistant, W or kW) is read every 30 s. The statistics show kWh per day, costs
  (`energy: {price_per_kwh: 0.32, currency: €}`) and the saving compared with running
  around the clock (average awake power × measured hours). `awake_above_watts: 25` also
  counts the server as awake while it boots or runs without its services.
- **Statistics over years** – daily summaries are kept when the detailed events are pruned
  by `history.retention_days` / `max_size_mb`, so the charts and the daily CSV keep going back.
- **Reports** – `reports: {weekly: true, monthly: true, weekday: mon, time: "08:00"}` sends a
  summary to your notification targets (`on_report: true`): wakes, timeouts, awake hours,
  boot time, kWh/costs/savings, and who woke the servers most. "Show weekly report" in the
  statistics tab shows it right away.
- **Who wakes the servers** – ranking by client IP and app (Jellyfin Android, Infuse,
  Swiftfin, browsers …) in the statistics.
- **Slow boot warning** – `boot_warning: {factor: 2}` warns (notification `on_slow_boot`,
  history, Home Assistant event) when a wake takes more than twice the usual time (median of
  the last 20, at least 5 wakes and 15 s more) – often a failing disk or an update.
- **CSV export** – daily summary and all events, from the statistics tab.
- **Prometheus/Grafana** – more metrics (`server_up`, `awake_seconds`, `idle_seconds`,
  `power_watts`, `energy_today_kwh`, `keep_awake_seconds`, `sleep_blocked`,
  `sleeps_total`, `someone_home`) and a ready dashboard:
  [`docs/grafana/wake-on-demand-dashboard.json`](docs/grafana/wake-on-demand-dashboard.json).
- **Calendar** – `calendar: {entity_id: calendar.movie_night, before_minutes: 10, match: ""}`
  wakes the server before every event of a Home Assistant calendar (optionally only events
  whose title contains `match`) and keeps it awake until the event ends.
- **Presence** – `presence: {entities: [person.mike, person.anna], away_idle_minutes: 10,
  wake_on_arrival: [big]}`: while nobody is home, auto-sleep uses the shorter idle time; when
  the first person comes home, the listed servers wake.
- **Backup windows** – `backup_windows: ["sun 03:00-05:00"]` wakes the server when the window
  starts, never puts it to sleep during the window, and puts it back to sleep right after the
  window if nobody used it.
- **Wake across VLANs** – a second wake-on-demand inside the server's network acts as relay:
  `wake_relay: {url: http://10.0.30.5:8080, token: "…"}` on the server; the relay instance
  needs `WAKE_API_TOKEN` set to that token (without a token `/relay/wake` is refused).
- **Home Assistant** – new MQTT entities: energy today, cost today, "kept awake by" (calendar,
  backup window or busy reason), someone home, and the events `slow_boot`, `busy` plus a hub
  event entity (`report`, `someone_home`, `nobody_home`). Three blueprints (wake when the TV
  turns on, keep awake while something is on, notify on events) and a dashboard card are in
  [`docs/homeassistant/`](docs/homeassistant/).
- **Roles** – with SSO, `DASHBOARD_ADMIN_GROUPS=admins` makes everyone else a "user": they
  see the overview and statistics and can wake, keep awake and put to sleep, but not change
  settings or see logs, history and client IPs. Password login is always admin.
- **Config history** – every save from the dashboard keeps the previous file (last 50). The
  YAML view lists the versions, shows a diff against the current file (secrets masked) and
  restores a version with one click.

### Diagnosis, safety and live view

All new options are off unless configured.

- **Self-check** – Settings → Self-check tests the setup without changing anything: config
  file and history writable, time zone, from which address the magic packet leaves (and a hint
  when the container is not in the server's network), SSH client and keys, every Home Assistant
  entity in the config, MQTT and the services. The Docker image shows its version there.
- **Test the sleep method** – a button in the server form checks SSH login (runs `true`
  instead of the sleep command), webhook reachability (TCP only, the hook is not called) or
  the Home Assistant entity/service, without putting anything to sleep.
- **Emergency power cycle** – `power_cycle: {entity_id: switch.big_plug, off_seconds: 15,
  max_per_day: 1}` on a server: when a wake times out, the smart plug is switched off and on
  and the server is woken again. Needs "Restore on AC power loss" / "Power on after AC loss" in
  the BIOS. Notification `on_power_cycle`, never while the UPS is on battery.
- **Audit log** – who did what: wakes, sleeps, keep-awake, switches, settings, history deletes
  from the dashboard (SSO user name, or "admin" for the password) and commands from Home
  Assistant. History → "Audit log".
- **Wake limit per client** – `forward_auth.wake_limit_per_day: 10`: a client (IP +
  User-Agent) that woke the servers this often in 24 h gets no more wakes; the overview names
  the app and offers "Ignore UA".
- **Day timeline** – statistics tab: per day, when each server was awake, with every wake
  (who and which app), sleep and warning.
- **Boot time trend** – monthly average boot time per server from the daily summaries, so it
  reaches back past the raw events. Rising times often mean a failing disk.
- **Live updates** – the dashboard gets wakes, sleeps and power changes pushed (Server-Sent
  Events on `/api/stream`) and only falls back to polling every 5 s when that does not work.
  The dot next to the name is green while live. Behind a proxy, turn off response buffering
  for `/api/stream` if updates arrive late (nginx: `X-Accel-Buffering` is already sent).
- **Dynamic electricity price** – `energy.price_sensor: sensor.tibber_price` counts costs with
  the price at that moment (Tibber, aWATTar, Octopus …); `price_per_kwh` stays the fallback.
- **UPS protection** – `ups: {entity_id: sensor.ups_status, state: OB, delay_minutes: 2,
  servers: [big]}`: while the UPS runs on battery no server is woken, and after the delay the
  listed servers (or all with a sleep method) are put to sleep. Notification `on_ups`, MQTT
  binary sensor "UPS on battery", hub events `on_battery` / `power_back`, Prometheus
  `wake_on_demand_on_battery` and `wake_on_demand_price_per_kwh`.

### Two instances, tokens, backup and more (1.5)

All new options are off unless configured.

- **Two instances** – with a Zoraxy in the DMZ and one inside, run one wake-on-demand next to
  each and give the second a `primary:` section (Settings → Two instances). It keeps its own
  ignore rules and quiet hours, but asks the leading instance to wake: one cooldown, one
  history, no double wakes. Requests that pass while the server is up are reported there, so
  auto-sleep sees them. Sleeping, schedules, calendar, backups, presence, UPS and reports run
  only on the leading instance. If it can't be reached, the second one wakes on its own. The
  self-check on both sides shows the connection. Server and service keys must match.
- **API tokens** – Settings → API tokens creates named tokens with only the permissions
  they need (`status`, `wake`, `metrics`, `control`, `hook`, `relay`, `peer`), shows each one
  once and lets you revoke them one by one. Tokens are accepted as `X-Wake-Token`, `Bearer`,
  Basic-auth password or `?token=`.
- **Integration API** – `GET /v1/state` (everything about every server) and
  `POST /v1/server/<key>/wake|sleep|keep-awake|switch` for the HACS integration and scripts.
- **Webhook for Sonarr / Radarr** – Settings → Connect → Webhook in Sonarr/Radarr, URL
  `http://<host>:8080/hook/wake/big?events=download` and a token with permission `hook` as
  password: the server wakes when a download is ready to import. The "Test" button of
  Sonarr/Radarr is answered without waking. New busy checks `sonarr`, `radarr` and `sabnzbd`
  keep the server awake while downloads are in the queue, post-processed or imported.
- **Backup** – Settings → Backup downloads the config and the whole history as one zip and
  restores it (all, only the config or only the history).
- **Update hint** – `update_check: true` asks GitHub twice a day and shows a link to the
  release notes on the overview. Nothing is installed.
- **Suggested wakes** – when a server is woken at about the same time on the same weekdays
  in at least 3 of the last 4 weeks, the overview suggests a scheduled wake 10 minutes
  earlier. One click adds it, "No thanks" hides it.
- **Waiting page** – progress bar and "about … s left" from the median boot time, own
  title, text and logo (`forward_auth.waiting_page_title`, `_text`, `_logo`).
- **Notes on days** – "BIOS update", "new disk": add them under the day timeline; they show
  up as markers in the daily charts.
- **Rights per server** – `dashboard.group_servers: {family: [big]}`: users of that SSO group
  only see and wake these servers. Groups that are not listed see all; admins see everything.
- **Passkeys** – after a password login, Settings → Passkeys → "Add passkey for this device".
  The login page then offers "Sign in with a passkey". Needs HTTPS (or localhost); behind a
  proxy that changes the host name set `DASHBOARD_ORIGIN=https://wake.example.com`.
- **Home Assistant integration (HACS)** – add this repository in HACS as a custom
  repository of type Integration, then Settings → Devices & services → Wake on Demand with
  the URL of port `8080` and a token with `status` and `control`. Every server becomes a
  device with status, buttons, switches and keep-awake, without MQTT. Details:
  [docs/homeassistant/integration.md](docs/homeassistant/integration.md).
- **Wake ledger** – every wake shows how long the server stayed up, how many real requests
  followed and, with a power sensor, the Wh and cost until it slept again (history,
  Statistics → Wake ledger, per week). A wake followed by at most 3 real requests (or only the
  same path again) is a **false wake**; when one path or app causes most of them, the overview
  offers "Ignore path" / "Ignore UA". `forward_auth.false_wake_requests` changes the limit
  (0 = off).
- **Jobs** – Settings → Jobs takes a list of steps per server in YAML, e.g. the night import:
  `wake` → `command: mountpoint -q /mnt/media` → `sabnzbd: {action: resume_pp}` →
  `wait_idle` (SABnzbd, Sonarr, Radarr) → `sabnzbd: {action: pause_pp}` → `sleep`. Start it
  with "Run now" on the overview, from Home Assistant, with `POST /v1/job/<job>/run` or on a
  `schedule:`; the overview shows the step it is on and the log. Auto-sleep waits while a job
  runs; `on_error: sleep` puts the server back to sleep when a step fails. Full example in
  `config.example.yaml`.
- **Assist sentences** – `docs/homeassistant/assist/`: "Weck Big", "Halte Big zwei Stunden
  wach", "Ist Big wach?" (German and English) for Home Assistant Assist, using the MQTT
  entities.

### New in 1.6

All new options are off unless configured. Examples for each are in `config.example.yaml`.

- **Quarantine** – `forward_auth.quarantine: {after: 3, days: 7, hours: 24}`: a client (IP +
  app) with 3 false wakes in 7 days may not wake the server for 24 hours after the last one.
  It simply sees the sleeping server. The overview lists blocked clients with "Release".
- **Cost per device** – Statistics → Wake ledger → Cost per device: wakes, false wakes, energy
  and cost per client. `forward_auth.client_names` (Settings → Proxy names) gives them names.
- **Cheapest hour** – a job with `cheapest: {window: "00:00-06:00", hours: 2}` runs in the
  cheapest two hours of that window. The prices come from the attributes of the price sensor
  (`raw_today`/`raw_tomorrow`, `today`/`tomorrow`, `data` …), as Nord Pool, EPEX Spot, Tibber
  or Energi Data Service publish them. Without prices it starts when the window begins.
- **Buttons in ntfy** – `notifications.actions: {url: https://wake.example.com, token: …}`
  adds "Keep awake 2 h", "Sleep now", "Cancel job" and "Run again" to ntfy messages. The phone
  calls `/v1/…` directly with that token (permission `control`), so it must reach the API port.
- **Family page** – `family_page: {enabled: true}` serves `/family` on the dashboard port: no
  login, only from private networks (or `networks:`), shows awake / starting / asleep and a
  "Wake" button. Behind a proxy list it under `trusted_proxies`.
- **Disk check** – `smart: true` (or `{devices: [/dev/sda], sudo: true, min_hours: 12}`) on a
  server with SSH sleep runs `smartctl` after a wake and warns about failing self-assessment,
  pending or new bad sectors, wear and heat. Needs smartmontools 7+ on the server.
- **Config backup to Git** – `config_backup: {repo: https://github.com/you/wake-config, token:
  …}` commits every saved change (GitHub, Gitea, Forgejo). Tokens and passwords are committed
  as `********` unless `secrets: true`.
- **Metrics** – energy, cost and false wakes per server, job runs and durations, quarantined
  clients and disk health for Prometheus and the Grafana dashboard.
- **Job templates and chains** – Settings → Jobs → "Add from template" inserts a ready-made
  job (night import, offsite backup, update window, ZFS scrub). `then: [backup]` on a job
  starts the next job after a run without errors.
- **Sleep prediction** – `predict: true` on a server learns from the used wakes of the last 6
  weeks when it is needed and wakes it 10 minutes before. `early_sleep_minutes: 15` lets it
  sleep sooner outside the usual times. Statistics → Usage pattern shows what it learned.
- **Wake on a DNS lookup** – `dns_prewake: {url: http://192.168.7.4:3000, username, password}`
  reads the AdGuard Home query log and starts waking as soon as a device resolves a service's
  hostname. Put the reverse proxy under `ignore_clients`, it resolves names too.
- **Lovelace card** – with the HACS integration add a card `type: custom:wake-on-demand-card`
  with `entity:` set to any entity of a server (see `docs/homeassistant/integration.md`). The
  card has a visual editor, so it can be set up without YAML.
- **Pi-hole 6** – `dns_prewake: {type: pihole, url: http://192.168.7.5, password: …}` reads the
  Pi-hole query log instead of AdGuard Home.
- **Connected plugins** – the overview lists the Zoraxy plugins and second instances that talk
  to this one, with version, last contact and last wake request.
- **More self-checks** – DNS query log, Git backup token, smartctl on the servers and the ntfy
  buttons are part of Settings → Self-check.
- **Jellyfin library scan** – a new job template; chain it after the night import.
- **Family page** – shows a progress bar while a server starts and "Ready!" when it is up.

### Login through Authelia or Authentik (optional)

Put the dashboard behind your reverse proxy with Authelia/Authentik forward-auth and let
wake-on-demand trust the user header the proxy sets:

```yaml
    environment:
      - DASHBOARD_AUTH_HEADER=Remote-User          # Authentik: X-authentik-username
      - DASHBOARD_TRUSTED_PROXIES=192.168.7.67     # the proxy's IP or network – required
      # - DASHBOARD_ALLOWED_GROUPS=admins          # optional (Remote-Groups / X-authentik-groups)
      # - DASHBOARD_GROUPS_HEADER=Remote-Groups
      # - DASHBOARD_ALLOWED_USERS=mike
      # - DASHBOARD_LOGOUT_URL=https://auth.example.com/logout
      # - DASHBOARD_ADMIN_GROUPS=admins            # optional: everyone else may only view and wake
```

The header is only trusted from `DASHBOARD_TRUSTED_PROXIES`; without that list SSO stays off.
`DASHBOARD_PASSWORD` can stay set as a fallback for direct LAN access, or be removed so the
dashboard only works through SSO.

**Keep the dashboard internal.** Forward-auth (`8080`) and dashboard (`8081`) listen on
separate ports, and each port only answers its own paths. If your reverse proxy sits in a
DMZ, allow only DMZ → `8080` in the firewall. The dashboard has a password, rate-limited
logins and CSRF protection, but it is meant for your LAN, not the internet. Set
`DASHBOARD_COOKIE_SECURE=true` if you put it behind HTTPS.

The container starts as root only to make the mounted `config.yaml` and `/data` writable for
its user, then drops to `PUID`/`PGID` (default `10001`). Set them to your host user if you
want to keep owning the files.

## Reverse proxy setup

Point the proxy's forward-auth URL for each sleeping service to:

```
http://<wake-on-demand-host>:8080/forward-auth
```

The proxy must pass the original host (`X-Forwarded-Host` or `Host`) and ideally the URI
(`X-Forwarded-Uri`). Make sure the proxy's forward-auth **timeout is at least
`server.timeout`**, otherwise the first request fails while the server is still booting.

Map public hostnames to services in `config.yaml` (or in the dashboard):

```yaml
servers:
  media:
    mac: "AA:BB:CC:DD:EE:FF"
    ip: "192.168.1.50"
    services:
      jellyfin:
        port: 8096
        hosts: [jellyfin.example.com]
```

One instance can wake several servers: add more entries under `servers`. They all need to
be in the same network/VLAN as wake-on-demand (or reachable by your broadcast address).

## Endpoints

| Endpoint | Purpose |
|---|---|
| `/forward-auth` | Called by the reverse proxy (any method) |
| `/check/<service>` | Manually wake and wait, e.g. from a script before backups (token) |
| `/status` | Reachability of all configured services (token) |
| `/health` | Liveness of wake-on-demand itself, never wakes anything |
| `/metrics` | Prometheus metrics (token) |
| `/relay/wake` | Send a magic packet in this network for another instance (POST, token required) |
| `/v1/state` | Everything about every server, for integrations (token `status`) |
| `/v1/server/<key>/<action>` | `wake`, `sleep`, `keep-awake` (`{"hours": 2}`), `switch` (`{"flag": "auto_sleep", "enabled": false}`) – POST, token `control` |
| `/v1/job/<job>/run`, `/v1/job/<job>/cancel` | Start or cancel a job (POST, token `control`) |
| `/hook/wake/<server>` | Webhook that wakes a server, e.g. from Sonarr/Radarr (POST, token `hook`, optional `?events=download,upgrade`) |
| `/peer/…` | Used by a second instance (token `peer`) |
| `/family` | Family status page with a wake button (only with `family_page:`, only from your networks) |

Home Assistant can also use `/check/<service>` and the MQTT topics; the dashboard API is for
the dashboard only.

Token: `X-Wake-Token: <token>`, `Authorization: Bearer <token>`, a Basic-auth password or
`?token=<token>` – either `WAKE_API_TOKEN` (may do everything) or a named token from
Settings → API tokens.

## Configuration

See [`config.example.yaml`](config.example.yaml) – every option is commented. The 1.0
single-server layout (`server:` + `services:` + `host_service_map:`) keeps working; when you
save in the dashboard it is rewritten in the `servers:` layout.

| Variable | Default | Purpose |
|---|---|---|
| `WAKE_CONFIG` | `/config/config.yaml` | Config path |
| `WAKE_DATA_DIR` | `/data` | Wake history database |
| `DASHBOARD_PASSWORD` | – | Enables the dashboard |
| `DASHBOARD_PORT` | `8081` | Dashboard port (same as `PORT` = no split) |
| `PORT` | `8080` | Forward-auth API port |
| `WAKE_API_TOKEN` | – | Token for `/check` and `/status` |
| `LOG_LEVEL` | `INFO` | `DEBUG` logs all proxy headers – handy when setting up a new proxy |
| `PUID` / `PGID` | `10001` | User the container runs as |
| `TZ` | `UTC` | Time zone for quiet hours and schedules, e.g. `Europe/Berlin` |
| `HASS_TOKEN` | – | Home Assistant long-lived access token (instead of `homeassistant.token`) |
| `MQTT_PASSWORD` | – | MQTT password (instead of `mqtt.password`) |
| `DASHBOARD_AUTH_HEADER` … | – | SSO through Authelia/Authentik, see above |
| `WAKE_BACKGROUND` | `1` | `0` turns off the background loop (auto-sleep, schedules, MQTT) |
| `WAKE_VERSION` | set by the image | Version shown in the self-check |
| `DASHBOARD_ORIGIN` | – | Public URL of the dashboard for passkeys, if the proxy changes the host |

## Security notes

- Run it **only on your internal network**; only the reverse proxy should reach it.
- Forward-auth here decides *availability*, not *identity* – keep your service's own
  login (or put a real auth provider in front).
- Requests for unknown hostnames are rejected with `403` and no details.

## Development

```bash
pip install -r requirements.txt pytest
pytest

# Home Assistant integration
pip install pytest-homeassistant-custom-component
pytest -c tests_ha/pytest.ini tests_ha
```

Changes per version are listed in [CHANGELOG.md](CHANGELOG.md).

## License

MIT

---

<div align="center">

<img src="docs/brand/me-logo.png" width="40" alt="ME"><br>
<sub>Made by <b>Mike Ehrenberg</b> · <a href="https://github.com/mikehr03">github.com/mikehr03</a> · <a href="LICENSE">MIT License</a></sub>

</div>
