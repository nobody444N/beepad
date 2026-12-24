#!/bin/sh
set -e
M="${WHISPER_MODEL:-base-q5_1}"
F="/models/ggml-${M}.bin"
if [ ! -f "$F" ]; then
  echo "Downloading model $M..."
  curl -fL -o "$F.tmp" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-${M}.bin"
  mv "$F.tmp" "$F"
fi
exec whisper-server --host 0.0.0.0 --port 9000 -m "$F" -l "${WHISPER_LANG:-auto}" -t 4
