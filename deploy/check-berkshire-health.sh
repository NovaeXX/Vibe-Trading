#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:8899}"
API_AUTH_KEY="${API_AUTH_KEY:-}"

echo "检查健康接口: ${BASE_URL}/health"
curl -fsS "${BASE_URL}/health"
echo

if [[ -z "${API_AUTH_KEY}" ]]; then
  echo "未设置 API_AUTH_KEY，只检查公开健康接口。"
  echo "如需检查 Berkshire 接口，请先执行：export API_AUTH_KEY=你的服务器访问密钥"
  exit 0
fi

echo "检查 AI Berkshire 功能列表: ${BASE_URL}/berkshire/features"
curl -fsS \
  -H "Authorization: Bearer ${API_AUTH_KEY}" \
  "${BASE_URL}/berkshire/features" >/tmp/berkshire_features.json

FEATURE_COUNT="$(grep -o '"id"' /tmp/berkshire_features.json | wc -l | tr -d ' ')"
if [[ "${FEATURE_COUNT}" != "8" ]]; then
  echo "Berkshire 功能数量异常: ${FEATURE_COUNT}"
  cat /tmp/berkshire_features.json
  exit 1
fi

echo "Berkshire 功能数量正常: ${FEATURE_COUNT}"
