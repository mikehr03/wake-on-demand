# Statistics and energy

[← Documentation](README.md)

![Statistics with wakes per day, awake hours, boot times and a weekday/hour heatmap](screenshots/statistics.png)

## Charts

- Wakes per day, awake hours per day and server, boot time per wake, a weekday × hour heatmap, wake
  triggers and suppressed polling. Each chart is also available as a table.
- **Day timeline** – per day, when each server was awake, with every wake (who and which app), sleep
  and warning.
- **Boot time trend** – monthly average per server. Rising times often mean a failing disk.
- **Who wakes the servers** – ranking by client IP and app (Jellyfin Android, Infuse, Swiftfin,
  browsers …).
- **Notes on days** – "BIOS update", "new disk": add them under the day timeline; they show up as
  markers in the daily charts.

![Timeline of one day: when each server was awake, every wake, sleep and warning](screenshots/timeline.png)

## Energy and costs

```yaml
servers:
  big:
    power_sensor: sensor.big_power   # power sensor in Home Assistant, W or kW
    awake_above_watts: 25            # optional: also counts as awake above this
energy:
  price_per_kwh: 0.32
  currency: "€"
  price_sensor: sensor.tibber_price  # optional: dynamic price
```

The power sensor is read every 30 s. The statistics show kWh per day, costs and the saving compared
with running around the clock (average awake power × measured hours). `awake_above_watts` also counts
the server as awake while it boots or runs without its services. With `price_sensor` costs use the
price at that moment (Tibber, aWATTar, Octopus …); `price_per_kwh` stays the fallback.

This needs the [`homeassistant:` section](homeassistant/README.md#connection).

## Wake ledger

Every wake shows how long the server stayed up, how many real requests followed and, with a power
sensor, the Wh and cost until it slept again. You find it in the history and, per week, under
Statistics → Wake ledger. It also marks [false wakes](waking.md#false-wakes).

**Cost per device (1.6)** adds up wakes, false wakes, energy and cost per client. Give your devices
names with `forward_auth.client_names: {192.168.10.21: Apple TV}` (Settings → Proxy names).

## Reports

`reports: {weekly: true, monthly: true, weekday: mon, time: "08:00"}` sends a summary to your
[notification targets](monitoring.md#notifications) (set `on_report: true` there): wakes, timeouts,
awake hours, boot time, kWh, costs, savings, and who woke the servers most. "Show weekly report" in
the statistics tab shows it right away.

## Storage and export

- `history: {retention_days: 90, max_size_mb: 50}`. When the size limit is hit, background polling and
  on/off records are deleted before wakes.
- Daily summaries are kept when the detailed events are pruned, so charts and the daily CSV go back
  for years.
- **CSV export** of the daily summary and all events, from the statistics tab.
