# Home Assistant integration (HACS)

[← Home Assistant](README.md)

The integration talks to the wake-on-demand **API port** (default `8080`) and polls
`GET /v1/state` every 15 seconds. It needs no MQTT broker. If you already use the MQTT
discovery, pick one of the two, or you get every entity twice.

## Install

1. HACS → three dots → **Custom repositories** → `https://github.com/mikehr03/wake-on-demand`,
   type **Integration**.
2. Install **Wake on Demand** and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → Wake on Demand.
4. URL: `http://<host>:8080`. Token: create one in the dashboard under Settings → API tokens
   with the scopes `status` and `control`. Without any tokens in the app the integration
   only shows the state; buttons and switches then fail with a clear error.

Without HACS, copy `custom_components/wake_on_demand` into your Home Assistant
`config/custom_components/` folder and restart.

## What you get

One device per server (linked to one device for the instance):

| Entity | What it shows or does |
| --- | --- |
| `binary_sensor.<server>_awake` | A service of the server answers. Attribute `services` lists each one. |
| `binary_sensor.<server>_waking` | A wake is running. |
| `sensor.<server>_status` | `asleep`, `waking`, `awake` or `busy`. |
| `sensor.<server>_last_wake` | Time of the last wake, attribute `result`. |
| `sensor.<server>_sleeps_in` | Seconds until auto-sleep. |
| `sensor.<server>_next_scheduled_wake` | Next wake from the schedule. |
| `sensor.<server>_kept_awake_until` / `_kept_awake_by` | Keep-awake timer and the reason (stream, busy check …). |
| `sensor.<server>_power`, `_energy_today`, `_cost_today` | Only with a power sensor in the app. |
| `button.<server>_wake` / `_sleep` | Sleep only with a sleep method. |
| `number.<server>_keep_awake` | Hours, 0 ends it. |
| `switch.<server>_auto_sleep`, `_wake_schedule`, `_quiet_hours` | The switches from the dashboard. |
| `sensor.<server>_last_wake_used` | `used` or `false` (false wake) for the last wake by a request. |
| `sensor.<server>_energy_of_the_last_wake` | Wh from the wake until it slept again, attribute `cost`. Only with a power sensor. |
| `sensor.<server>_<job>` | Status of each job (`never`, `running`, `ok`, `error`, `cancelled`) with step, current step, message and next run as attributes. |
| `button.<server>_<job>_run_now` / `_cancel` | Start or cancel the job. |
| `sensor.<server>_predicted_use` | Only with `predict` on the server: when it is usually needed next. Attributes `share`, `usual`, `weeks`. |
| `binary_sensor.<server>_disk_problem` | Only with `smart` on the server: the last SMART check found a problem. Attributes `checked`, `disks`, `warnings`, `max_temperature`. |
| `binary_sensor.wake_on_demand_on_battery`, `_someone_home` | Only with UPS or presence configured. |

Diagnostic sensors: last and typical boot time, idle time, quiet hours.

## Lovelace card

The integration ships a card and loads it in every dashboard, so no resource needs to be added.
Edit a dashboard → Add card → "Wake on Demand". The card has a visual editor (server, name,
show jobs). In YAML:

```yaml
type: custom:wake-on-demand-card
entity: sensor.big_status   # any entity of the server's device
name: Big                   # optional
show_jobs: true             # optional
```

It shows the status, a boot progress bar while it wakes (from the typical boot time), power,
energy and cost today, a disk warning, the prediction, each job with its state and a run or
cancel button, and the buttons wake, sleep and keep awake for 2 hours.

With the MQTT bridge instead of the integration the prediction is the sensor "Predicted use"
(timestamp, attributes `share` and `usual`).

## Actions

`wake_on_demand.wake`, `wake_on_demand.sleep` and `wake_on_demand.keep_awake` take one or
more server devices. `keep_awake` takes `hours` (0 ends it, -1 keeps the server awake until
you end it):

```yaml
action: wake_on_demand.keep_awake
data:
  device_id: <device id of Big>
  hours: 3
```

## Options

Configure → update interval (5–300 seconds). If the token is revoked, Home Assistant asks
for a new one.

## Two instances

Add the leading instance. A second instance with `primary:` forwards its wakes there anyway,
so its entities would only repeat the same servers.
