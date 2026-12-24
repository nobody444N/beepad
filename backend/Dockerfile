# Slim image (limited server storage): 2-stage build, static ffmpeg, no compiler toolchain at runtime.
FROM python:3.11-slim-bookworm AS build
ENV PIP_NO_CACHE_DIR=1
# libolm + toolchain: only to build python-olm (matrix-nio E2EE), discarded afterwards
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake libolm-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=certs . /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt PIP_CERT=/etc/ssl/certs/ca-certificates.crt
COPY requirements.txt .
RUN python -m venv /opt/venv && /opt/venv/bin/pip install -r requirements.txt \
    && find /opt/venv -name "__pycache__" -type d -prune -exec rm -rf {} + \
    && find /opt/venv -name "tests" -type d -prune -exec rm -rf {} +

FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/opt/venv/bin:$PATH
# libolm3 (runtime, ~0.5 MB); curl/ps/ping for the diagnostic scripts
RUN apt-get update && apt-get install -y --no-install-recommends libolm3 curl procps iputils-ping \
    && rm -rf /var/lib/apt/lists/*
COPY --from=certs . /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt PIP_CERT=/etc/ssl/certs/ca-certificates.crt
# static ffmpeg (~40 MB) instead of the Debian package (~250 MB with dependencies): KaiOS <-> WAV/opus audio conversion
COPY --from=mwader/static-ffmpeg:7.1 /ffmpeg /usr/local/bin/ffmpeg
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY app ./app
COPY diagnostics ./diagnostics
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh diagnostics/*.sh && useradd -m kaios && mkdir -p /data && chown kaios /data
USER kaios
EXPOSE 8080 8765
ENTRYPOINT ["./entrypoint.sh"]
