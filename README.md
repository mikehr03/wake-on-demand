# wake-on-demand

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

Since 1.1 it comes with a **web dashboard** for status, history, logs and settings – no more
terminal for day-to-day use.

| Overview | Overview (dark, German) |
|---|---|
| ![Dashboard overview](docs/screenshots/overview.png) | ![Dashboard overview in dark mode, German](docs/screenshots/overview-dark-de.png) |
| **Settings** | **Waiting page** |
| ![Settings editor](docs/screenshots/settings.png) | ![Waiting page shown while the server boots](docs/screenshots/waiting-page.png) |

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
- Optional token for the manual `/check/<service>` and `/status` endpoints
- Three dependencies, Docker image runs as non-root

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

Image tags: `1` (latest 1.x, recommended), `1.1`, `1.1.0`, `latest`.

`--network host` is required so the broadcast reaches your LAN. The forward-auth API listens
on port `8080`, the dashboard on port `8081`.

To build it yourself instead: `git clone` this repo and use `build: .` in the compose file.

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
  suppressed requests, unknown hosts and config changes. Stored in SQLite under `/data`
  (90 days).
- **Logs** – live log view with filter, instead of `docker logs -f`.
- **Settings** – servers, services, hostnames, timeouts and ignore rules as a form. Saving
  validates the config, writes `config.yaml` (previous version kept as `config.yaml.bak`)
  and applies it immediately. Comments in `config.yaml` are not kept when the dashboard
  saves it. Mount the file with `:ro` to make it read-only in the dashboard.

### Extras

- **Waiting page for browsers** – a page load in a browser gets a "waking up…" page right
  away that reloads itself until the service is up, instead of a blank tab that spins for
  minutes (and may hit the proxy's timeout). Apps and API calls are still held as before.
  Needs a proxy that passes the forward-auth response body on non-2xx answers (Zoraxy,
  Traefik, Caddy and nginx `auth_request` with an error page do). Turn it off with
  `forward_auth.waiting_page: false`.
- **Quiet hours** – `quiet_hours: "01:00-07:00"` per server: no automatic wakes in that
  window (container time, set `TZ`), "Wake now" still works.
- **Notifications** – ntfy, Gotify, Discord or any JSON webhook (e.g. Home Assistant) on
  wake started / server up / timeout / unknown host, with a test button.
- **Proxy names** – `proxies: {"10.0.20.2": "DMZ Zoraxy"}` so the history shows which proxy
  asked.
- **Test button** per server – sends one magic packet and checks the service ports before
  you save.
- **YAML view** – edit the file directly (comments are kept), export and import it.
- **Prometheus** – `GET /metrics` on the API port (token-protected like `/status`, also as
  `Authorization: Bearer <token>`).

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

Token: `X-Wake-Token: <token>` header or `?token=<token>`, set via `WAKE_API_TOKEN`.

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
| `TZ` | `UTC` | Time zone for quiet hours, e.g. `Europe/Berlin` |

## Security notes

- Run it **only on your internal network**; only the reverse proxy should reach it.
- Forward-auth here decides *availability*, not *identity* – keep your service's own
  login (or put a real auth provider in front).
- Requests for unknown hostnames are rejected with `403` and no details.

## Development

```bash
pip install -r requirements.txt pytest
pytest
```

## License

MIT
