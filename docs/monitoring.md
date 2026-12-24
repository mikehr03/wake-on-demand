# Monitoring

[← Documentation](README.md)

## Self-check

Settings → Self-check tests the setup without changing anything:

- config file and history writable, time zone
- from which address the magic packet leaves, with a hint when the container is not in the server's
  network
- SSH client and keys, every Home Assistant entity in the config, MQTT and the services
- **(1.6)** DNS query log, Git backup token, `smartctl` on the servers and the ntfy buttons

The Docker image shows its version there.

![Self-check of files, network path, SSH key, Home Assistant entities and services](screenshots/self-check.png)

## Notifications

Targets are ntfy, Gotify, Discord or any JSON webhook (e.g. Home Assistant), with a test button.

```yaml
notifications:
  language: en                     # en | de
  targets:
    - type: ntfy                   # ntfy | gotify | discord | webhook
      url: https://ntfy.sh/my-topic
      token: ""
```

| Event | Default | When |
|---|---|---|
| `on_wake` | on | Magic packet sent |
| `on_ready` | off | Server answered |
| `on_timeout` | on | Server did not come up in time |
| `on_rejected` | off | Request for an unknown host (at most once per host and hour) |
| `on_sleep` / `on_sleep_failed` | off / on | Server sent to sleep, or that failed |
| `on_awake_long` | on | "Not sleeping" warning |
| `on_slow_boot` | on | Slow boot warning |
| `on_report` | off | Weekly or monthly report |
| `on_power_cycle` | on | Emergency power cycle |
| `on_ups` | on | UPS on battery or back |
| `on_job_done` / `on_job_failed` | off / on | Job finished |
| `on_job_started` **(1.6)** | off | Job started |
| `on_quarantine` **(1.6)** | on | Client blocked after false wakes |
| `on_disk_warning` **(1.6)** | on | Disk check found a problem |

**Buttons in ntfy (1.6)** – `notifications.actions: {url: https://wake.example.com, token: …}` adds
"Keep awake 2 h", "Sleep now", "Cancel job" and "Run again" to ntfy messages. The phone calls `/v1/…`
directly with that token (permission `control`), so it must reach the API port.

## Slow boot warning

`boot_warning: {factor: 2}` warns when a wake takes more than twice the usual time (median of the last
20, at least 5 wakes and 15 s more). Often that is a failing disk or an update.

## Disk check (1.6)

`smart: true` (or `{devices: [/dev/sda], sudo: true, min_hours: 12}`) on a server with
[SSH sleep](sleeping.md#sleep-methods) runs `smartctl` after a wake and warns about a failing
self-assessment, pending or new bad sectors, wear and heat. It needs smartmontools 7+ on the server.

## Prometheus and Grafana

`GET /metrics` on the API port, protected by a [token](api.md#tokens) with permission `metrics` when
tokens are configured. A ready dashboard is in
[`grafana/wake-on-demand-dashboard.json`](grafana/wake-on-demand-dashboard.json).

Among the metrics: `server_up`, `awake_seconds`, `idle_seconds`, `power_watts`, `energy_today_kwh`,
`keep_awake_seconds`, `sleep_blocked`, `sleeps_total`, `someone_home`, `on_battery` and
`price_per_kwh`, all with the prefix `wake_on_demand_`. New in 1.6: energy, cost and false wakes per
server, job runs and durations, quarantined clients and disk health.
