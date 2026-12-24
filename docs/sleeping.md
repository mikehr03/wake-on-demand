# Sleeping

[← Documentation](README.md)

Everything on this page is off until you configure it for a server.

![Server settings with quiet hours, scheduled wake, auto-sleep and dependencies](screenshots/settings-power.png)

## Sleep methods

`sleep:` per server, one of:

- `method: ssh` – runs `command` (default `systemctl suspend`) as `user` on the server. Mount a
  private key into the container (e.g. `./id_ed25519:/config/id_ed25519:ro`) and put its public key
  into the server's `authorized_keys`, ideally restricted to that one command. Host keys are
  remembered in `/data/known_hosts`.
- `method: webhook` – POSTs `{"action": "sleep"}` to `url` (optional bearer `token`).
- `method: homeassistant` – calls a Home Assistant service, e.g. `service: script.turn_on`,
  `entity_id: script.big_sleep`.

**Test it without sleeping:** a button in the server form checks the SSH login (runs `true` instead
of the sleep command), webhook reachability (TCP only, the hook is not called) or the Home Assistant
entity/service.

## Auto-sleep

`auto_sleep: {idle_minutes: 60}` puts the server to sleep after that long without a request through
the proxy.

- Requests matching the ignore rules don't count, so background polling doesn't keep it awake.
- It never sleeps while requests are waiting, while "keep awake" is on, or while a server that
  depends on it is awake.
- Only traffic through the proxy is seen. A LAN client talking to the server directly (SMB, SSH) is
  not; use a busy check for that.

## Busy checks

Auto-sleep first asks whether the server is still doing something, and tries again 5 minutes later
if so. A failing check counts as busy.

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
  - type: sonarr                   # queue not empty (also: radarr)
    url: http://192.168.1.50:8989
    api_key: "…"
  - type: sabnzbd                  # downloading or post-processing
    url: http://192.168.1.20:8080
    api_key: "…"
```

## Keep awake

Button in the overview (1/3/8 hours or until switched off), also in Home Assistant.

## Backup windows

`backup_windows: ["sun 03:00-05:00"]` wakes the server when the window starts, never puts it to sleep
during the window, and puts it back to sleep right after if nobody used it.

## Presence

```yaml
presence:
  entities: [person.mike, person.anna]
  away_idle_minutes: 10            # shorter idle time while nobody is home
  wake_on_arrival: [big]           # wake when the first person comes home
```

## UPS protection

```yaml
ups:
  entity_id: sensor.ups_status
  state: OB
  delay_minutes: 2
  servers: [big]                   # empty = all with a sleep method
```

While the UPS runs on battery no server is woken, and after the delay the listed servers are put to
sleep. Sends the notification `on_ups`.

## "Not sleeping" warning

`awake_warning_hours: 6` sends a notification and shows a badge when a server has been up longer than
that, at most once per period.
