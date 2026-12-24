#!/bin/sh
# Ping internal services
for u in "$WHISPER_URL" "$PIPER_URL/health"; do
  printf '%s -> ' "$u"; curl -s -o /dev/null -m 5 -w '%{http_code}\n' "$u" || echo KO
done
