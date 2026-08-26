#!/usr/bin/env bash
set -euo pipefail

api_url="${1:-http://127.0.0.1:8770/api/novae/v1/health}"
public_url="${2:-http://127.0.0.1/}"
quant_health_url="${3:-http://127.0.0.1:8770/api/novae/v1/quant/health}"

curl --fail --silent --show-error --max-time 15 "$api_url" >/dev/null
curl --fail --silent --show-error --max-time 15 "$public_url" >/dev/null
quant_health="$(curl --fail --silent --show-error --max-time 15 "$quant_health_url")"
if ! grep -q '"sourceHealth"' <<<"$quant_health"; then
  printf 'NOVAE quant health response is malformed: %s\n' "$quant_health" >&2
  exit 1
fi

printf 'NOVAE health check passed: %s, %s, %s\n' "$api_url" "$public_url" "$quant_health_url"
