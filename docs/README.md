# Documentation

New here? Start with the [quick start](../README.md#-quick-start), then set up your
[reverse proxy](reverse-proxy.md). Every option is also shown with a comment in
[`config.example.yaml`](../config.example.yaml).

**Set up**

| Page | What it covers |
|---|---|
| [Installation](installation.md) | Docker, systemd, image tags, file permissions, upgrading |
| [Reverse proxy and network](reverse-proxy.md) | Forward-auth, DMZ and VLANs, two instances, relay |
| [Configuration](configuration.md) | `config.yaml`, health checks, dependencies, environment variables |
| [Dashboard](dashboard.md) | Pages, language and theme, app install, config history, backup, family page |
| [Login and security](login.md) | Password, passkeys, Authelia/Authentik, roles, what to expose |

**Use**

| Page | What it covers |
|---|---|
| [Waking](waking.md) | Waiting page, schedules, quiet hours, prediction, DNS lookup, false wakes |
| [Sleeping](sleeping.md) | Sleep methods, auto-sleep, busy checks, keep awake, UPS |
| [Jobs](jobs.md) | Fixed steps such as a night import, templates, chains, cheapest hours |
| [Statistics and energy](statistics.md) | Charts, costs, wake ledger, reports, export |
| [Monitoring](monitoring.md) | Notifications, self-check, warnings, Prometheus and Grafana |

**Connect**

| Page | What it covers |
|---|---|
| [Home Assistant](homeassistant/README.md) | HACS integration, MQTT, blueprints, Assist, card |
| [API and webhooks](api.md) | Endpoints, tokens, Sonarr/Radarr |
| [Development](development.md) | Running the tests |

Features marked **(1.6)** need version 1.6 or newer. Everything optional is off until you
configure it, unless a page says otherwise.
