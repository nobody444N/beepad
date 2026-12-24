# Piper = official binary (bundles onnxruntime + espeak) + mini server using the standard library.
# Avoids pip piper-tts / onnxruntime / numpy (~250 MB smaller image).
FROM python:3.11-slim-bookworm
ARG PIPER_VERSION=2023.11.14-2
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=certs . /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt PIP_CERT=/etc/ssl/certs/ca-certificates.crt
RUN A="$(uname -m)" \
    && curl -fsSL --retry 6 --retry-all-errors --retry-delay 3 -o /tmp/piper.tgz \
       "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_${A}.tar.gz" \
    && tar -xzf /tmp/piper.tgz -C /opt && rm /tmp/piper.tgz \
    && apt-get purge -y curl && apt-get autoremove -y
WORKDIR /app
COPY server.py .
EXPOSE 5000
CMD ["python", "/app/server.py"]
