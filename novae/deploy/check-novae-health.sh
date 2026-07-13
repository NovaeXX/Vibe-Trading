#!/usr/bin/env bash
set -euo pipefail

api_url="${1:-http://127.0.0.1:8770/api/novae/v1/health}"
public_url="${2:-http://127.0.0.1/}"

curl --fail --silent --show-error --max-time 15 "$api_url" >/dev/null
curl --fail --silent --show-error --max-time 15 "$public_url" >/dev/null

printf 'NOVAE health check passed: %s, %s\n' "$api_url" "$public_url"
