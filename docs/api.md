# API and webhooks

[← Documentation](README.md)

All of these are on the API port (`8080`), except `/family`, which is on the dashboard port.

| Endpoint | Purpose | Permission |
|---|---|---|
| `/forward-auth` | Called by the reverse proxy (any method) | – |
| `/health` | Liveness of wake-on-demand itself, never wakes anything | – |
| `/check/<service>` | Manually wake and wait, e.g. from a script before backups | `wake` |
| `/status` | Reachability of all configured services | `status` |
| `/metrics` | Prometheus metrics | `metrics` |
| `GET /v1/state` | Everything about every server, for integrations | `status` |
| `POST /v1/server/<key>/<action>` | `wake`, `sleep`, `keep-awake` (`{"hours": 2}`), `switch` (`{"flag": "auto_sleep", "enabled": false}`) | `control` |
| `POST /v1/job/<job>/run`, `/cancel` | Start or cancel a [job](jobs.md) | `control` |
| `POST /hook/wake/<server>` | Webhook that wakes a server, optional `?events=download,upgrade` | `hook` |
| `POST /relay/wake` | Send a magic packet in this network for another instance | `relay` |
| `/peer/…` | Used by a second instance and the Zoraxy plugin | `peer` |
| `/family` | [Family page](dashboard.md#family-page-16), only from your networks | – |

The dashboard's own `/api/…` paths are for the dashboard only.

## Tokens

Settings → API tokens creates named tokens with only the permissions they need, shows each one once
and lets you revoke them one by one. `WAKE_API_TOKEN` (or `api_token`) also works and may do
everything.

Send the token as `X-Wake-Token: <token>`, `Authorization: Bearer <token>`, Basic-auth password or
`?token=<token>`.

As soon as any token is configured, `/status`, `/check` and `/metrics` need one.

## Sonarr and Radarr

Settings → Connect → Webhook in Sonarr/Radarr:

- URL `http://<host>:8080/hook/wake/big?events=download`
- Password: a token with permission `hook`

The server then wakes when a download is ready to import. The "Test" button of Sonarr/Radarr is
answered without waking. The [busy checks](sleeping.md#busy-checks) `sonarr`, `radarr` and `sabnzbd`
keep the server awake until the import is done.
