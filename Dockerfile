FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    AGORA_DATA_DIR=/data AGORA_TRUST_PROXY=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY agora ./agora
COPY web ./web
COPY examples ./examples

RUN useradd --create-home --uid 10001 agora && mkdir -p /data && chown agora /data
USER agora
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
# One worker: runs, gates and quotas live in this process. Scale by running more instances behind sticky sessions.
CMD ["uvicorn", "agora.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
