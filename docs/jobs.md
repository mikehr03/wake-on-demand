# Jobs

[← Documentation](README.md)

A job is a fixed list of steps for one server, e.g. a night import: wake, check the mount, let
SABnzbd post-process, wait until everything is idle, sleep.

```yaml
jobs:
  import:
    name: Night import
    server: big
    schedule: "daily 03:00"
    on_error: sleep                 # or stay (default)
    steps:
      - wake
      - command: "mountpoint -q /mnt/media"
      - sabnzbd: {url: http://192.168.1.20:8080, api_key: "…", action: resume_pp}
      - wait_idle:
          checks:
            - {type: sabnzbd, url: http://192.168.1.20:8080, api_key: "…"}
            - {type: sonarr, url: http://192.168.1.50:8989, api_key: "…"}
          timeout_minutes: 240
      - sabnzbd: {url: http://192.168.1.20:8080, api_key: "…", action: pause_pp}
      - sleep
```

Edit jobs in the dashboard under Settings → Jobs. Auto-sleep waits while a job runs.

## Steps

| Step | What it does |
|---|---|
| `wake`, `sleep` | Wake the server or put it to sleep |
| `command` | Run a command over the SSH sleep settings, exit code 0 = ok |
| `http` | Call a URL |
| `sabnzbd` | `resume_pp`, `pause_pp`, `resume` or `pause` |
| `homeassistant` | Call a Home Assistant service |
| `wait` | Wait a number of seconds |
| `wait_idle` | Wait until [busy checks](sleeping.md#busy-checks) are idle (default: the server's own) |

`optional: true` lets a step fail without stopping the job. `on_error: sleep` puts the server back to
sleep when a step fails.

## Starting a job

- "Run now" on the overview, which also shows the current step and the log and can cancel the job
- `schedule:` in the config
- Home Assistant (button and status sensor per job)
- `POST /v1/job/<job>/run`, see [API](api.md)

## Cheapest hours (1.6)

`cheapest: {window: "00:00-06:00", hours: 2}` instead of `schedule:` runs the job in the cheapest two
hours of that window. The prices come from the attributes of `energy.price_sensor`
(`raw_today`/`raw_tomorrow`, `today`/`tomorrow`, `data` …), as Nord Pool, EPEX Spot, Tibber or Energi
Data Service publish them. Without prices it starts when the window begins.

## Templates and chains (1.6)

- **Templates** – Settings → Jobs → "Add from template" inserts a ready-made job: night import,
  offsite backup, update window, ZFS scrub or Jellyfin library scan.
- **Chains** – `then: [backup]` starts the next job after a run without errors, e.g. first the import,
  then the library scan.
