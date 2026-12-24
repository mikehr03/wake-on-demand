"""Constants for the Wake on Demand integration."""

DOMAIN = "wake_on_demand"

# The service is not part of the integration, the setup dialog links here
INSTALL_URL = "https://github.com/mikehr03/wake-on-demand/blob/main/docs/installation.md"

CONF_URL = "url"
CONF_TOKEN = "token"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 15
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 300

FLAGS = ("auto_sleep", "wake_schedule", "quiet_hours")

SERVICE_WAKE = "wake"
SERVICE_SLEEP = "sleep"
SERVICE_KEEP_AWAKE = "keep_awake"
