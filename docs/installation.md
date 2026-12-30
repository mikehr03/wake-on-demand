# Installation

[← Documentation](README.md)

## Docker

Prebuilt images for **amd64** and **arm64** (e.g. Raspberry Pi) are published to GitHub
Container Registry. The compose setup is in the [quick start](../README.md#-quick-start).
Without compose:

```bash
docker run -d --name wake-on-demand --network host --restart unless-stopped \
  -e DASHBOARD_PASSWORD=change-me -e TZ=Europe/Berlin \
  -v "$PWD/config.yaml:/config/config.yaml" -v "$PWD/data:/data" \
  ghcr.io/mikehr03/wake-on-demand:1
```

- `--network host` is required so the broadcast reaches your LAN.
- The forward-auth API listens on port `8080`, the dashboard on port `8081`.
- Image tags: `1` (latest 1.x, recommended), a minor version such as `1.8`, an exact version
  such as `1.8.0`, and `latest`.
- To build it yourself, clone this repo and use `build: .` in the compose file.

### File permissions

The container starts as root only to make the mounted `config.yaml` and `/data` writable for
its user, then drops to `PUID`/`PGID` (default `10001`). Set them to your host user if you
want to keep owning the files.

## Without Docker (systemd)

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
WAKE_CONFIG=/opt/wake-on-demand/config.yaml DASHBOARD_PASSWORD=change-me DASHBOARD_PORT=8081 \
  venv/bin/gunicorn --config gunicorn.conf.py "app:create_app()"
```

Keep **one worker** (`-w 1`) and scale with threads: the wake cooldown lives in memory.

## Upgrading

All 1.x releases are drop-in updates. Your `config.yaml` keeps working, and new options stay
off until you configure them:

```bash
docker compose pull && docker compose up -d
```

Afterwards open **Settings → Self-check** in the dashboard. It lists anything that is missing.
What changed in each version is in the [changelog](../CHANGELOG.md).

### From 1.7 to 1.8

Only the Home Assistant card changes. Update the integration in HACS, restart Home Assistant and reload
the browser. Cards you already have keep working and get the new look.

### From 1.6 to 1.7

Nothing to change in the config. The dashboard has a new design and is dark by default; reload the
browser once. Light and automatic are in the menu (•••) in the header.

### From 1.5 to 1.6

No new dependencies, no database changes. Besides pulling the image:

- If you use the HACS integration, update it in HACS as well and restart Home Assistant. It brings the
  Lovelace card and the sensors "Predicted use" and "Disk problem".
- Reload the browser once (or clear the cache of the installed app), so the dashboard loads the new
  version.
- Run **Settings → Self-check**. It now also tests the DNS query log, the Git backup token, `smartctl`
  on awake servers and the ntfy buttons.

### From 1.4 to 1.5

- `WAKE_API_TOKEN` keeps working and may do everything. New tokens under Settings → API tokens
  can do less. As soon as any token is configured, `/status`, `/check` and `/metrics` need one
  (as before with `api_token`).
- The history database gets five new columns for the wake ledger on the first start. This
  happens by itself; older wakes simply have no values.
- False wake detection is **on** with a limit of 3 requests. Set
  `forward_auth.false_wake_requests: 0` to turn it off.
- The Home Assistant integration (HACS) is optional. It can run next to the MQTT discovery,
  but then every entity exists twice.
- New dependency: `webauthn` (passkeys).

### From 1.1 to 1.4

- Make sure `TZ` is set (quiet hours, schedules, timeline) and `/data` is mounted writable
  (history, statistics, audit log, config versions).
- Optional: mount an SSH key for "sleep via SSH" (see `docker-compose.yml`) and set
  `HASS_TOKEN` / `MQTT_PASSWORD` for Home Assistant.
- New in the image: `openssh-client` (for "sleep via SSH") and `paho-mqtt`.

### From 1.0

The single `server:` layout keeps working unchanged. To get the dashboard, adjust your compose
file:

```yaml
    environment:
      - DASHBOARD_PASSWORD=change-me   # enables the dashboard on port 8081
      - TZ=Europe/Berlin               # for quiet hours
    volumes:
      - ./config.yaml:/config/config.yaml   # remove ":ro" so the dashboard can save
      - ./data:/data                        # new: wake history (SQLite)
```

- The first time you **save in the dashboard**, `config.yaml` is rewritten in the new
  `servers:` layout. Comments are not kept; the previous file stays next to it as
  `config.yaml.bak`. If you want to keep your comments, edit in the YAML view instead.
- Reverse proxy in a DMZ? Allow it to reach port **8080** only, never **8081**.
- Without `DASHBOARD_PASSWORD` the dashboard stays off. The browser waiting page is on by
  default; set `forward_auth.waiting_page: false` to keep the 1.0 behaviour.
