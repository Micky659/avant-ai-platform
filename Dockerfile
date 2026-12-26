FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    AVANT_DATA_DIR=/data AVANT_TRUST_PROXY=1 PORT=8000

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY avant ./avant
COPY web ./web
COPY examples ./examples
COPY docs ./docs
COPY eval/planted/results.json ./eval/planted/results.json
COPY eval/pilot/results/summary.json ./eval/pilot/results/summary.json

RUN useradd --create-home --uid 10001 avant && mkdir -p /data && chown avant /data
USER avant
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health')"
# One worker: runs, gates and quotas live in this process. Scale by running more instances behind sticky sessions.
# Hosts such as Render and Cloud Run pass the port in $PORT.
CMD ["sh", "-c", "exec uvicorn avant.app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
