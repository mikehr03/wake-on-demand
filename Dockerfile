FROM python:3.12-slim
ARG VERSION=dev

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WAKE_CONFIG=/config/config.yaml \
    WAKE_DATA_DIR=/data \
    PORT=8080 \
    DASHBOARD_PORT=8081 \
    WAKE_VERSION=${VERSION}

WORKDIR /app
COPY requirements.txt .
# openssh-client: optional "sleep via SSH"
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir -r requirements.txt \
 && useradd -r -m -u 10001 wake \
 && mkdir -p /data /config && chown wake:wake /data
COPY app.py history.py dashboard.py notify.py waiting_page.py timeplan.py power.py automation.py mqtt_ha.py busy.py \
     tokens.py peer.py updates.py passkey.py ledger.py jobs.py prices.py smart.py gitbackup.py family.py predict.py dnswake.py \
     gunicorn.conf.py docker-entrypoint.sh ./
COPY static ./static
COPY LICENSE THIRD-PARTY-NOTICES.md ./
COPY licenses ./licenses

# Starts as root only to fix ownership of mounted files, then runs as PUID/PGID (default 10001).
EXPOSE 8080 8081
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["gunicorn", "--config", "/app/gunicorn.conf.py", "app:create_app()"]
