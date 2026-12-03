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
- Optional token for the manual `/check/<service>` and `/status` endpoints
- Single file, three dependencies, Docker image runs as non-root

## Quick start (Docker)

Prebuilt images for **amd64** and **arm64** (e.g. Raspberry Pi) are published to
GitHub Container Registry:

```bash
mkdir wake-on-demand && cd wake-on-demand
curl -O https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/docker-compose.yml
curl -o config.yaml https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/config.example.yaml
# edit config.yaml: MAC, IP, services, hostnames
docker compose up -d
```

Or directly:

```bash
docker run -d --name wake-on-demand --network host --restart unless-stopped \
  -v "$PWD/config.yaml:/config/config.yaml:ro" ghcr.io/mikehr03/wake-on-demand:1
```

Image tags: `1` (latest 1.x, recommended), `1.0`, `1.0.0`, `latest`.

`--network host` is required so the broadcast reaches your LAN. The service listens on
port `8080`.

To build it yourself instead: `git clone` this repo and use `build: .` in the compose file.

### Without Docker (systemd)

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
WAKE_CONFIG=/opt/wake-on-demand/config.yaml \
  venv/bin/gunicorn -w 1 --threads 32 --timeout 180 -b 0.0.0.0:8080 "app:create_app()"
```

Keep **one worker** (`-w 1`) and scale with threads – the wake cooldown lives in memory.

## Reverse proxy setup

Point the proxy's forward-auth URL for each sleeping service to:

```
http://<wake-on-demand-host>:8080/forward-auth
```

The proxy must pass the original host (`X-Forwarded-Host` or `Host`) and ideally the URI
(`X-Forwarded-Uri`). Make sure the proxy's forward-auth **timeout is at least
`server.timeout`**, otherwise the first request fails while the server is still booting.

Map public hostnames to services in `config.yaml`:

```yaml
host_service_map:
  jellyfin.example.com: jellyfin
```

## Endpoints

| Endpoint | Purpose |
|---|---|
| `/forward-auth` | Called by the reverse proxy (any method) |
| `/check/<service>` | Manually wake and wait, e.g. from a script before backups (token) |
| `/status` | Reachability of all configured services (token) |
| `/health` | Liveness of wake-on-demand itself, never wakes anything |

Token: `X-Wake-Token: <token>` header or `?token=<token>`, set via `WAKE_API_TOKEN`.

## Configuration

See [`config.example.yaml`](config.example.yaml) – every option is commented.
Environment variables: `WAKE_CONFIG` (config path), `WAKE_API_TOKEN`, `LOG_LEVEL`
(`DEBUG` logs all proxy headers – handy when setting up a new proxy).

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
