# Home Assistant

[← Documentation](../README.md)

There are two ways to see and control your servers in Home Assistant. Pick **one**, or every entity
exists twice.

| | HACS integration | MQTT discovery |
|---|---|---|
| Needs | URL and token | An MQTT broker |
| Setup | In the Home Assistant UI | `mqtt:` in `config.yaml` |
| Extras | Actions, [dashboard card](integration.md#dashboard-card) | Event entities, blueprints, Assist sentences |
| Details | [integration.md](integration.md) | below |

## Connection

wake-on-demand can also use Home Assistant itself, for [smart plugs](../waking.md#machines-without-wake-on-lan),
[power sensors](../statistics.md#energy-and-costs), calendars, presence or a UPS. For that it needs
access, no matter which way you picked above:

```yaml
homeassistant:
  url: http://homeassistant.local:8123
  token: "long-lived access token"      # from your HA profile, or the HASS_TOKEN variable
```

## MQTT discovery

```yaml
mqtt:
  host: 192.168.1.20
  username: wake
  password: "…"                         # or the MQTT_PASSWORD variable
```

Every server appears as a device with:

- **Sensors** – awake, waking, quiet hours active, status, last wake, last wake trigger, awake since,
  idle for, auto-sleep in, last/average boot time, wakes 24 h/7 days, next scheduled wake, kept awake
  until, kept awake by (calendar, backup window or busy reason), energy today, cost today, predicted
  use **(1.6)**, and "reachable" per service
- **Buttons** – Wake, Sleep, and run/cancel per job
- **Switches** – Auto-sleep, Scheduled wake, Quiet hours
- **Number** – Keep awake (hours)
- **Event** – `wake`, `ready`, `timeout`, `sleep`, `sleep_failed`, `awake_long`, `power_up`,
  `power_down`, `slow_boot`, `busy`, `power_cycle` for automations

A hub device shows totals, someone home, UPS on battery and its own event entity (`report`,
`someone_home`, `nobody_home`, `on_battery`, `power_back`). Topics are listed in
[`mqtt_ha.py`](../../mqtt_ha.py).

## Ready to use with MQTT

- **Blueprints** in [`blueprints/`](blueprints/): wake when the TV turns on, keep awake while something
  is on, notify on events.
- **Dashboard card** from built-in cards: [`dashboard-card.yaml`](dashboard-card.yaml).
- **Assist sentences** in [`assist/`](assist/), German and English: "Weck Big", "Halte Big zwei Stunden
  wach", "Ist Big wach?". Setup is described at the top of
  [`wake_on_demand_assist.yaml`](assist/wake_on_demand_assist.yaml).
