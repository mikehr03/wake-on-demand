# Waking

[← Documentation](README.md)

A request through the proxy wakes the server and is held until the service answers. Many requests
at once share a single wake, and a cooldown (`wake_cooldown`) prevents packet spam. This page
covers everything that changes when and how a server wakes.

## Waiting page

A page load in a browser gets a "waking up…" page right away that reloads itself until the service
is up, instead of a blank tab that spins for minutes (and may hit the proxy's timeout). It shows a
progress bar and "about … s left" from the median boot time. Apps and API calls are still held.

![Waiting page shown while the server boots](screenshots/waiting-page.png)

- The proxy must pass the forward-auth response body on non-2xx answers. Zoraxy, Traefik, Caddy and
  nginx (`auth_request` with an error page) do.
- Own title, text and logo: `forward_auth.waiting_page_title`, `_text`, `_logo`.
- Turn it off with `forward_auth.waiting_page: false`.

## Ignore rules

Apps that poll in the background would keep waking the server. Requests that match
`forward_auth.ignore_wake_paths` (path prefixes) or `ignore_wake_user_agents` (part of the
User-Agent) never wake it. The overview shows which requests woke a server most often and adds a
rule with one click.

## Quiet hours

No automatic wakes in these windows; "Wake now" still works. The times are container time, so set
`TZ`.

```yaml
quiet_hours:
  - "mon-fri 23:00-06:00"
  - "sat,sun 01:00-09:00"
```

A single `"01:00-07:00"` works too, as do `weekdays`, `weekend` and German day names (`werktags`,
`mo-fr`). A window that runs past midnight belongs to the day it starts on.

**Exceptions** make quiet hours apply only from outside. Set them per server, or under
`forward_auth` for all servers:

```yaml
quiet_hours_except:
  proxies: ["Internal Zoraxy"]      # IP, network or a name from proxies:
  clients: [192.168.0.0/16]
```

Client IPs come from `X-Forwarded-For` / `X-Real-IP`, so only use `clients` if your proxy sets that
header itself. Matching the proxy is the safer choice.

## Waking ahead of time

- **Schedule** – `wake_schedule: ["mon-fri 18:00", "sat,sun 10:00"]`. The server then gets the full
  idle time before auto-sleep may act.
- **Suggested wakes** – when a server is woken at about the same time on the same weekdays in at
  least 3 of the last 4 weeks, the overview suggests a scheduled wake 10 minutes earlier. One click
  adds it, "No thanks" hides it.
- **Calendar** – `calendar: {entity_id: calendar.movie_night, before_minutes: 10, match: ""}` wakes
  the server before every event of a Home Assistant calendar (optionally only events whose title
  contains `match`) and keeps it awake until the event ends.
- **Presence** – `wake_on_arrival: [big]` under `presence:` wakes the listed servers when the first
  person comes home. See [Sleeping](sleeping.md#presence) for the whole section.
- **Prediction (1.6)** – `predict: true` on a server learns from the used wakes of the last 6 weeks
  when it is needed and wakes it 10 minutes before. With `early_sleep_minutes: 15` it also sleeps
  sooner outside the usual times. Statistics → Usage pattern shows what it learned.
- **DNS lookup (1.6)** – starts waking as soon as a device resolves a service's hostname, a few
  seconds before the first request. It reads the query log of AdGuard Home or Pi-hole 6:

  ```yaml
  dns_prewake:
    url: http://192.168.7.4:3000
    username: admin
    password: "…"
    ignore_clients: ["192.168.7.67"]   # the reverse proxy resolves names too
    # type: pihole                     # Pi-hole 6: only url and password (an app password works)
  ```

## False wakes

A wake that is followed by at most 3 real requests, or only by the same path again, is marked as a
**false wake**. Typically an app checked in at night. When one path or app causes most of them, the
overview offers "Ignore path" / "Ignore UA". `forward_auth.false_wake_requests` changes the limit
(0 = off); this check is on by default.

- **Wake limit per client** – `forward_auth.wake_limit_per_day: 10`: a client (IP + User-Agent) that
  woke the servers this often in 24 h gets no more wakes. The overview names the app and offers
  "Ignore UA".
- **Quarantine (1.6)** – `forward_auth.quarantine: {after: 3, days: 7, hours: 24}`: a client with 3
  false wakes in 7 days may not wake the server for 24 hours after the last one. It simply sees the
  sleeping server. The overview lists blocked clients with "Release".

What a wake costs is in the [wake ledger](statistics.md#wake-ledger).

## Machines without Wake-on-LAN

`wake_method: homeassistant` (or `both`) wakes through Home Assistant, e.g. with a smart plug:

```yaml
wake_method: homeassistant
ha_wake: {service: switch.turn_on, entity_id: switch.big_wol}
```

This needs the [`homeassistant:` section](homeassistant/README.md#connection).

## Emergency power cycle

`power_cycle: {entity_id: switch.big_plug, off_seconds: 15, max_per_day: 1}`: when a wake times out,
the smart plug is switched off and on and the server is woken again. It needs "Restore on AC power
loss" / "Power on after AC loss" in the BIOS, sends the notification `on_power_cycle`, and never runs
while the UPS is on battery.
