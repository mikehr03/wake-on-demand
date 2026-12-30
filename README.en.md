# Wake on Demand for Home Assistant

> [!IMPORTANT]
> **This is only the integration, not the service.** Wake on Demand itself runs separately with
> Docker and is not installed by HACS or the Marketplace. Without the running service the
> integration has nothing to connect to.

Wake on Demand wakes a sleeping server via Wake-on-LAN when someone opens one of its services. This
integration shows your servers in Home Assistant and lets you control them.

## Setup

1. **Run the service with Docker**, in the same network as the sleeping server:
   [installation guide](docs/installation.md).
2. Download this integration and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → Wake on Demand.
4. Enter the address of the service, `http://<host>:8080`, and a token. Create the token in the
   dashboard of the service under Settings → API tokens, with the scopes `status` and `control`.

## What you get

- Status of each server: asleep, waking, awake or busy, with last wake, boot time and time until sleep
- Buttons to wake it, put it to sleep and run jobs, and a keep-awake timer
- Switches for auto-sleep, scheduled wake and quiet hours
- Energy and cost, if the service has a power sensor
- A dashboard card, ready to use: edit a dashboard → Add card → **Wake on Demand** → Save
- Actions for automations

All entities and options: [integration documentation](docs/homeassistant/integration.md).

![The card in dark and light, as compact card and as history](docs/screenshots/ha-card.png)

The service has its own web dashboard:

![Dashboard of the service](docs/screenshots/overview.png)
