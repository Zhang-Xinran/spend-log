FROM python:3.11-slim

# tzdata so the daily sync runs at SYNC_HOUR in the TZ set in fly.toml.
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server/requirements.txt server/
RUN pip install --no-cache-dir -r server/requirements.txt
COPY server server
COPY web web

ENV DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8080
# --proxy-headers so the app sees Fly's HTTPS scheme (for secure cookies).
CMD ["uvicorn", "main:app", "--app-dir", "server", "--host", "0.0.0.0", "--port", "8080", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
