FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WAKE_CONFIG=/config/config.yaml

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -r -m -u 10001 wake
COPY app.py .

USER wake
EXPOSE 8080
# One worker keeps the wake cooldown state shared; threads handle concurrent waits.
CMD ["gunicorn", "--workers", "1", "--threads", "32", "--timeout", "180", "--bind", "0.0.0.0:8080", "app:create_app()"]

