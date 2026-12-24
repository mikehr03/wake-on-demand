# Reverse proxy and network

[← Documentation](README.md)

## Forward-auth

Point the proxy's forward-auth URL for each sleeping service to:

```
http://<wake-on-demand-host>:8080/forward-auth
```

- The proxy must pass the original host (`X-Forwarded-Host` or `Host`) and ideally the URI
  (`X-Forwarded-Uri`).
- The proxy's forward-auth **timeout must be at least the server's `timeout`** (default 120
  seconds). Otherwise the first request fails while the server is still booting.
- `LOG_LEVEL=DEBUG` logs all proxy headers, which helps when you set up a new proxy.

Then map the public hostnames to services in `config.yaml` or in the dashboard:

```yaml
servers:
  media:
    mac: "AA:BB:CC:DD:EE:FF"
    ip: "192.168.1.50"
    services:
      jellyfin:
        port: 8096
        hosts: [jellyfin.example.com]
```

## Where to run it

Wake-on-LAN is a **broadcast**, and broadcasts don't cross routers or VLANs. Run
wake-on-demand in the **same network/VLAN as the sleeping server**. The reverse proxy can live
anywhere, it only needs to reach wake-on-demand over HTTP.

| Setup | Use |
|---|---|
| Reverse proxy in a DMZ / other VLAN than the server | wake-on-demand, running in the server's VLAN |
| Zoraxy and server in the same network | either; the [Zoraxy plugin](https://github.com/mikehr03/zoraxy-wake-on-demand) is simpler |
| Any other reverse proxy (Traefik, Caddy, nginx, …) | wake-on-demand |

If the proxy sits in a DMZ, allow only DMZ → `8080` in the firewall, never `8081`. More in
[Login and security](login.md).

## Two instances

With one proxy in the DMZ and one inside, run a wake-on-demand next to each and give the second
one a `primary:` section (Settings → Two instances):

```yaml
primary:
  url: http://192.168.7.10:8080     # API port of the leading instance
  token: "…"                        # a token there with permission peer
  name: dmz                         # shown in its history and self-check
```

- The second instance keeps its own ignore rules and quiet hours, but asks the leading one to
  wake: one cooldown, one history, no double wakes.
- Requests that pass while the server is up are reported to the leading instance, so auto-sleep
  sees them.
- Sleeping, schedules, calendar, backups, presence, UPS and reports run only on the leading
  instance.
- If the leading instance can't be reached, the second one wakes on its own.
- Server and service keys must match. The self-check on both sides shows the connection.

The overview lists every Zoraxy plugin and second instance that talks to this one, with
version, last contact and last wake request **(1.6)**.

## Relay: wake across VLANs

A second wake-on-demand inside the server's network can send only the magic packet. Set this on
the server:

```yaml
wake_relay:
  url: http://10.0.30.5:8080
  token: "…"
```

The token must exist on the relay instance: either as its `WAKE_API_TOKEN` or as a named
[token](api.md#tokens) with permission `relay`. Without any token `/relay/wake` is refused.

## Proxy names

`proxies: {"10.0.20.2": "DMZ Zoraxy"}` makes the history show which proxy asked.
