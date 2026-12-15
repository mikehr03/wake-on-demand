"""Gunicorn settings: API on PORT, dashboard on DASHBOARD_PORT (if set)."""
import os

_port = os.environ.get("PORT", "8080")
_dash = os.environ.get("DASHBOARD_PORT", "")

bind = [f"0.0.0.0:{_port}"] + ([f"0.0.0.0:{_dash}"] if _dash and _dash != _port else [])
# One worker keeps the wake cooldown state shared; threads handle concurrent waits.
workers = 1
threads = 32
timeout = 180
