#!/usr/bin/env bash
set -euo pipefail

container="${NOVAE_CODEX_SOURCE_CONTAINER:-ai-berkshire-vibe-trading-1}"
source_token="${NOVAE_CODEX_SOURCE_TOKEN:-/var/lib/docker/volumes/ai-berkshire_vibe-oauth/_data/auth/codex.json}"
target_token="${NOVAE_CODEX_TARGET_TOKEN:-/var/lib/novae/.local/share/oauth-cli-kit/auth/codex.json}"
proxy="${NOVAE_CODEX_PROXY:-http://host.docker.internal:7899}"

# Refresh in the owning Vibe process first so only one credential store rotates
# the OAuth refresh token. NOVAE consumes an atomic read-only snapshot.
docker exec \
  -e NOVAE_CODEX_PROXY="$proxy" \
  "$container" \
  python -c 'import os; from oauth_cli_kit import get_token; get_token(min_ttl_seconds=300, proxy=os.environ["NOVAE_CODEX_PROXY"])'

python3 - "$source_token" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text(encoding="utf-8"))
required = ("access", "refresh", "expires", "account_id")
if any(not data.get(key) for key in required):
    raise SystemExit("Codex OAuth token snapshot is incomplete")
PY

target_dir="$(dirname "$target_token")"
install -d -m 0700 -o novae -g novae "$target_dir"
temp_token="$(mktemp "$target_dir/.codex.json.XXXXXX")"
trap 'rm -f "$temp_token"' EXIT
install -m 0600 -o novae -g novae "$source_token" "$temp_token"
mv -f "$temp_token" "$target_token"
trap - EXIT
