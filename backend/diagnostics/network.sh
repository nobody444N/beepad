#!/bin/sh
for h in "$MATRIX_HOMESERVER" "https://tdqr.ovh/api/stations/station_8002" "https://prim.iledefrance-mobilites.fr"; do
  printf '%s -> ' "$h"; curl -s -o /dev/null -m 8 -w '%{http_code} %{time_total}s\n' "$h" || echo KO
done
