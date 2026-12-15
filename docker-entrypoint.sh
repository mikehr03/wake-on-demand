#!/bin/sh
# Make the config file and data folder writable for the app user, then drop root.
set -e
PUID="${PUID:-10001}"
PGID="${PGID:-10001}"
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$WAKE_DATA_DIR"
  chown "$PUID:$PGID" "$WAKE_DATA_DIR" 2>/dev/null || true
  # Fails silently for read-only (:ro) mounts – the dashboard then shows the config read-only.
  [ -f "$WAKE_CONFIG" ] && chown "$PUID:$PGID" "$WAKE_CONFIG" 2>/dev/null || true
  export HOME=/tmp
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi
exec "$@"
