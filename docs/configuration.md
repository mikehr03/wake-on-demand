# Configuration

[← Documentation](README.md)

Everything lives in one `config.yaml`. You can edit it by hand or in the
[dashboard](dashboard.md), which validates it and applies it without a restart.
[`config.example.yaml`](../config.example.yaml) contains every option with a comment.

## Servers and services

```yaml
servers:
  media:                             # key: a-z, 0-9, - _ .
    name: "Media Server"
    mac: "AA:BB:CC:DD:EE:FF"
    ip: "192.168.1.50"
    services:
      jellyfin:
        port: 8096
        hosts: [jellyfin.example.com]
        health_path: /health
```

One instance can wake several servers: add more entries under `servers`. They all need to be in
the same network/VLAN as wake-on-demand (or reachable by your broadcast address, or through a
[relay](reverse-proxy.md#relay-wake-across-vlans)).

The 1.0 layout (`server:` + `services:` + `host_service_map:`) keeps working. When you save in
the dashboard it is rewritten in the `servers:` layout.

## HTTP health check

With `health_path: /health` a service only counts as up when that path answers with a status
below 400. Without it, an open port is enough, and Jellyfin for example answers 503 while it
starts, which shows up as a short 502. Use `health_https: true` for HTTPS ports (certificates
are not checked).

## Dependencies

`depends_on: [nas]` wakes the NAS first and waits until it answers. Auto-sleep leaves the NAS on
while the media server is up.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `WAKE_CONFIG` | `/config/config.yaml` | Config path |
| `WAKE_DATA_DIR` | `/data` | Wake history database |
| `PORT` | `8080` | Forward-auth API port |
| `DASHBOARD_PASSWORD` | – | Enables the dashboard |
| `DASHBOARD_PORT` | `8081` | Dashboard port (same as `PORT` = no split) |
| `DASHBOARD_COOKIE_SECURE` | – | Set to `true` when the dashboard runs behind HTTPS |
| `DASHBOARD_ORIGIN` | – | Public URL of the dashboard for passkeys, if the proxy changes the host |
| `DASHBOARD_AUTH_HEADER` … | – | Login through Authelia/Authentik, see [Login and security](login.md#authelia-or-authentik) |
| `WAKE_API_TOKEN` | – | Token that may do everything, see [API](api.md#tokens) |
| `HASS_TOKEN` | – | Home Assistant long-lived access token (instead of `homeassistant.token`) |
| `MQTT_PASSWORD` | – | MQTT password (instead of `mqtt.password`) |
| `TZ` | `UTC` | Time zone for quiet hours and schedules, e.g. `Europe/Berlin` |
| `PUID` / `PGID` | `10001` | User the container runs as |
| `LOG_LEVEL` | `INFO` | `DEBUG` logs all proxy headers, handy when setting up a new proxy |
| `WAKE_BACKGROUND` | `1` | `0` turns off the background loop (auto-sleep, schedules, MQTT) |
| `WAKE_VERSION` | set by the image | Version shown in the self-check |
