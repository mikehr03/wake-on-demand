# Login and security

[← Documentation](README.md)

## Keep it internal

- Run wake-on-demand **only on your internal network**. Only the reverse proxy should reach it.
- Forward-auth (`8080`) and dashboard (`8081`) listen on separate ports, and each port only
  answers its own paths. If your reverse proxy sits in a DMZ, allow only DMZ → `8080` in the
  firewall.
- The dashboard has a password, rate-limited logins and CSRF protection, but it is meant for your
  LAN, not the internet. Set `DASHBOARD_COOKIE_SECURE=true` if you put it behind HTTPS.
- Forward-auth here decides *availability*, not *identity*. Keep your service's own login, or put
  a real auth provider in front.
- Requests for unknown hostnames are rejected with `403` and no details. Responses never contain
  internal IPs or hostnames.

## Passkeys

After a password login, open Settings → Passkeys → "Add passkey for this device" (Face ID, Touch
ID, Windows Hello, security keys). The login page then offers "Sign in with a passkey". This needs
HTTPS (or localhost). Behind a proxy that changes the host name, set
`DASHBOARD_ORIGIN=https://wake.example.com`.

## Authelia or Authentik

Put the dashboard behind your reverse proxy with Authelia/Authentik forward-auth and let
wake-on-demand trust the user header the proxy sets:

```yaml
    environment:
      - DASHBOARD_AUTH_HEADER=Remote-User          # Authentik: X-authentik-username
      - DASHBOARD_TRUSTED_PROXIES=192.168.7.67     # the proxy's IP or network – required
      # - DASHBOARD_ALLOWED_GROUPS=admins          # optional (Remote-Groups / X-authentik-groups)
      # - DASHBOARD_GROUPS_HEADER=Remote-Groups
      # - DASHBOARD_ALLOWED_USERS=mike
      # - DASHBOARD_LOGOUT_URL=https://auth.example.com/logout
      # - DASHBOARD_ADMIN_GROUPS=admins            # optional: everyone else may only view and wake
```

The header is only trusted from `DASHBOARD_TRUSTED_PROXIES`; without that list SSO stays off.
`DASHBOARD_PASSWORD` can stay set as a fallback for direct LAN access, or be removed so the
dashboard only works through SSO.

## Roles and rights per server

- **Roles** – with SSO, `DASHBOARD_ADMIN_GROUPS=admins` makes everyone else a "user". Users see
  the overview and statistics and can wake, keep awake and put to sleep, but not change settings
  or see logs, history and client IPs. Password login is always admin.
- **Rights per server** – `dashboard.group_servers: {family: [big]}`: users of that SSO group only
  see and wake these servers. Groups that are not listed see all; admins see everything.

## Audit log

History → "Audit log" shows who did what: wakes, sleeps, keep-awake, switches, settings and history
deletes from the dashboard (SSO user name, or "admin" for the password) and commands from Home
Assistant.
