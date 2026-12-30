# Dashboard

[← Documentation](README.md)

Open `http://<host>:8081` and sign in with `DASHBOARD_PASSWORD`. Without that variable the
dashboard is disabled. It is available in English and German (browser language by default), switch
with DE/EN in the header. It is dark by default; light and automatic (follows the device) are in the
menu (•••) next to it. Both choices are remembered per browser.

![Dashboard overview](screenshots/overview.png)

## Pages

The navigation floats at the bottom of the screen. The overview starts with one line per server that
says what it is doing right now.

- **Overview** – every server and service (awake/asleep), last wake and how long the boot took,
  cooldown, "Wake now" buttons, and the requests that woke a server most often. Apps that poll in
  the background show up there; one click adds their path or User-Agent to the ignore rules.
- **History** – wakes (with host, path, User-Agent, client and which proxy asked), suppressed
  requests, unknown hosts, sleeps, on/off records, warnings, config changes and the audit log.
  Stored in SQLite under `/data` (90 days by default, adjustable).
- **Statistics** – timeline, charts, energy and costs, see [Statistics](statistics.md).
- **Logs** – live log view with filter, instead of `docker logs -f`.
- **Settings** – servers, services, hostnames, timeouts and ignore rules as a form, plus the YAML
  view and the [self-check](monitoring.md#self-check).

![Settings](screenshots/settings.png)

![History with wakes, sleeps and suppressed requests](screenshots/history.png)

## Saving settings

As soon as something differs from the saved settings, a bar above the navigation shows the number
of changes with **Discard** and **Save**, and changed fields are marked with their previous value.

Saving validates the config, writes `config.yaml` (the previous version is kept as
`config.yaml.bak`) and applies it immediately. The form does not keep comments in `config.yaml`.
Mount the file with `:ro` to make it read-only in the dashboard.

- **YAML view** – edit the file directly (comments are kept), export and import it.
- **Test button** per server – sends one magic packet and checks the service ports before you
  save.
- **Config history** – every save keeps the previous file (last 50). The YAML view lists the
  versions, shows a diff against the current file (secrets masked) and restores a version with
  one click.

## Backup

- **Download** – Settings → Backup downloads the config and the whole history as one zip and
  restores it (all, only the config or only the history).
- **To Git (1.6)** – `config_backup: {repo: https://github.com/you/wake-config, token: …}`
  commits every saved change (GitHub, Gitea, Forgejo). Tokens and passwords are committed as
  `********` unless you set `secrets: true`.

## Install as an app

![Overview, settings and family page on a phone](screenshots/phone.png)

Open the dashboard on your phone and choose "Add to Home Screen". Browsers only offer this over
HTTPS (or `localhost`), so put the dashboard behind your internal reverse proxy with a
certificate.

## Live updates

Wakes, sleeps and power changes are pushed to the dashboard (Server-Sent Events on
`/api/stream`). It falls back to polling every 5 s when that does not work. The dot next to the
language switch is teal while live. Behind a proxy, turn off response buffering for `/api/stream` if
updates arrive late (nginx: `X-Accel-Buffering` is already sent).

## Update hint

`update_check: true` asks GitHub twice a day and shows a link to the release notes on the
overview. Nothing is installed.

## Family page (1.6)

`family_page: {enabled: true}` serves a plain status page at `/family` on the dashboard port. It
needs no login and only answers private networks (or the ones in `networks:`). It shows awake,
starting (with a progress bar) or asleep, "Ready!" when the server is up, and a "Wake" button.
Behind a proxy, list the proxy under `trusted_proxies`.
