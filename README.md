<div align="center">

<img src="docs/brand/banner.png" alt="wake-on-demand by Mike Ehrenberg: Wake-on-LAN for your reverse proxy" width="100%">

**Wake a sleeping server automatically when someone opens one of its services.**
**No manual Wake-on-LAN, no always-on power bill.**

[![CI](https://github.com/mikehr03/wake-on-demand/actions/workflows/ci.yml/badge.svg)](https://github.com/mikehr03/wake-on-demand/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mikehr03/wake-on-demand)](https://github.com/mikehr03/wake-on-demand/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Quick start](#-quick-start) · [Documentation](docs/README.md) · [Changelog](CHANGELOG.md) · [Deutsch ↓](#-deutsch)

</div>

---

`wake-on-demand` is a small forward-auth endpoint for your reverse proxy (Zoraxy, Traefik, Caddy,
nginx, …). Before each request the proxy asks it whether the request may pass:

- **Service is up** → passes immediately.
- **Service is down** → a Wake-on-LAN magic packet is sent and the request is held until the service
  answers. The user just sees a slower first load.

```
Browser ──► Reverse proxy ──forward-auth──► wake-on-demand ──WoL──► sleeping server
                 │                               │  polls port until up
                 └──────────── proxied request ──┴──────────────► service (e.g. Jellyfin)
```

I use it to keep my storage/media server in S3 sleep most of the day while Jellyfin and Seerr stay
reachable from anywhere.

![Dashboard overview](docs/screenshots/overview.png)

## ✨ Features

- **Wakes on the first request** and holds it until the service really answers. Many requests share
  one wake, and [ignore rules](docs/waking.md#ignore-rules) keep background polling from waking it.
- **[Web dashboard](docs/dashboard.md)** with status, history, logs and settings. Dark or light, made
  for the phone too and installable as an app. Switch between English and German in the header.
- **[Puts servers back to sleep](docs/sleeping.md)** when idle, via SSH, a webhook or Home Assistant,
  and can check for playback, downloads or backups first.
- **[Wakes ahead of time](docs/waking.md#waking-ahead-of-time)** by schedule, calendar or presence, and
  stays quiet during quiet hours.
- **[Statistics and costs](docs/statistics.md)**: awake hours, boot times, energy, and what each wake
  costs.
- **[Home Assistant](docs/homeassistant/README.md)** through HACS or MQTT, with a
  [dashboard card](docs/homeassistant/integration.md#dashboard-card) that comes with the integration.
- **[Jobs](docs/jobs.md)** such as a night import: wake, work, wait, sleep.
- **[Notifications and monitoring](docs/monitoring.md)**: ntfy, Gotify, Discord, Prometheus, Grafana and
  a self-check of the whole setup.
- **Several servers, several proxies**: dependencies between servers, and
  [two instances](docs/reverse-proxy.md#two-instances) with one history.

Sleep, schedules, energy and the other extras are off until you configure them.

## 🚀 Quick start

Run it with Docker in the **same network/VLAN as the sleeping server**, because Wake-on-LAN broadcasts
don't cross routers. The reverse proxy can be [anywhere](docs/reverse-proxy.md#where-to-run-it).

```bash
mkdir wake-on-demand && cd wake-on-demand
curl -O https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/docker-compose.yml
curl -o config.yaml https://raw.githubusercontent.com/mikehr03/wake-on-demand/main/config.example.yaml
# edit docker-compose.yml: DASHBOARD_PASSWORD, TZ
# edit config.yaml: MAC, IP, services, hostnames (or later in the dashboard)
docker compose up -d
```

1. Open the dashboard at `http://<host>:8081` and check your server under Settings.
2. Point your proxy's forward-auth URL to `http://<host>:8080/forward-auth`, with a timeout of at least
   120 seconds. Details: [Reverse proxy](docs/reverse-proxy.md).
3. Put the server to sleep and open the service.

Running without Docker, image tags and upgrading: [Installation](docs/installation.md).

> **Using Zoraxy in the same network as the server?** The native plugin
> **[zoraxy-wake-on-demand](https://github.com/mikehr03/zoraxy-wake-on-demand)** needs no extra
> container.

## 📚 Documentation

| Set up | Use | Connect |
|---|---|---|
| [Installation](docs/installation.md) | [Waking](docs/waking.md) | [Home Assistant](docs/homeassistant/README.md) |
| [Reverse proxy and network](docs/reverse-proxy.md) | [Sleeping](docs/sleeping.md) | [API and webhooks](docs/api.md) |
| [Configuration](docs/configuration.md) | [Jobs](docs/jobs.md) | [Development](docs/development.md) |
| [Dashboard](docs/dashboard.md) | [Statistics and energy](docs/statistics.md) | [Changelog](CHANGELOG.md) |
| [Login and security](docs/login.md) | [Monitoring](docs/monitoring.md) | [All options](config.example.yaml) |

## 🖼️ Screenshots

| Statistics | Day timeline |
|---|---|
| ![Statistics with wakes per day, awake hours, boot times and a weekday/hour heatmap](docs/screenshots/statistics.png) | ![Timeline of one day: when each server was awake, every wake, sleep and warning](docs/screenshots/timeline.png) |
| **Waiting page** | **Settings** |
| ![Waiting page shown while the server boots](docs/screenshots/waiting-page.png) | ![Settings with a save bar that counts the changes](docs/screenshots/settings.png) |
| **On the phone** (overview, settings, family page) | **Light mode** |
| ![Overview, settings and family page on a phone](docs/screenshots/phone.png) | ![Dashboard overview in light mode](docs/screenshots/overview-light.png) |

**Card for Home Assistant**, included in the integration

![Home Assistant card: full view in dark and light, compact rows and the last 24 hours](docs/screenshots/ha-card.png)

## ⚠️ Good to know

- Keep it on your internal network. From a DMZ, allow only port `8080`, never the dashboard on `8081`.
- It decides whether a service is *available*, not who may use it. Keep the service's own login.
- Auto-sleep only sees traffic that goes through the proxy. For direct access (SMB, SSH) add a
  [busy check](docs/sleeping.md#busy-checks).

## License

**MIT**, see [LICENSE](LICENSE). Icons, Python packages and the base system in the container image keep their own
licenses: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

---

## 🇩🇪 Deutsch

**Weckt einen schlafenden Server automatisch, sobald jemand einen seiner Dienste öffnet.**

Der Reverse Proxy fragt vor jeder Anfrage bei wake-on-demand nach. Läuft der Dienst, geht die Anfrage
sofort durch. Schläft der Server, wird er per Wake-on-LAN geweckt und die Anfrage wartet, bis der Dienst
antwortet. Danach kann er bei Leerlauf von selbst wieder schlafen gehen.

1. Mit Docker **im selben Netz/VLAN wie der Server** starten, Befehle siehe [Quick start](#-quick-start).
2. Dashboard unter `http://<host>:8081` öffnen und den Server eintragen. Deutsch oder Englisch wählst du
   oben mit DE/EN.
3. Im Proxy die Forward-Auth-Adresse `http://<host>:8080/forward-auth` setzen, Timeout mindestens 120
   Sekunden.

![Dashboard auf Deutsch](docs/screenshots/overview-dark-de.png)

Für Home Assistant gibt es eine [Integration](docs/homeassistant/integration.md), die ihre Karte gleich
mitbringt: Dashboard bearbeiten → Karte hinzufügen → „Wake on Demand“ → Speichern.

Aus einer DMZ nur Port `8080` freigeben, nie das Dashboard auf `8081`. Alle Details stehen in der
[Dokumentation](docs/README.md) (Englisch).

---

<div align="center">

<img src="docs/brand/me-logo.png" width="40" alt="ME"><br>
<sub>Made by <b>Mike Ehrenberg</b> · <a href="https://github.com/mikehr03">github.com/mikehr03</a> · <a href="LICENSE">MIT License</a></sub>

</div>
