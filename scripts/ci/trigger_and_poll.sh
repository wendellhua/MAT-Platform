#!/usr/bin/env bash
# MAT-Platform CI 回归触发与轮询示例脚本（Bash / FR-F15-03）
set -euo pipefail

SERVER_URL="${1:?Usage: $0 <SERVER_URL> <API_TOKEN> <SUITE_ID> [APP_ID]}"
API_TOKEN="${2:?Missing API_TOKEN}"
SUITE_ID="${3:?Missing SUITE_ID}"
APP_ID="${4:-}"
TIMEOUT_SEC="${TIMEOUT_SEC:-1800}"

TMP_BODY="$(mktemp)"
trap 'rm -f "$TMP_BODY"' EXIT

HTTP_CODE=$(curl -sS -o "$TMP_BODY" -w "%{http_code}" \
  -X POST "${SERVER_URL%/}/api/v1/ci/trigger" \
  -H "X-API-Token: ${API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{\"app_id\":\"${APP_ID}\",\"suite_id\":\"${SUITE_ID}\",\"wait\":true}")

if [[ "$HTTP_CODE" == "200" ]] && grep -q '"schema_version"' "$TMP_BODY"; then
  cat "$TMP_BODY"
  grep -q '"risk_level": *"HIGH"' "$TMP_BODY" && exit 1 || exit 0
fi

TASK_ID=$(python3 -c "import json,sys; print(json.load(open('$TMP_BODY'))['task_id'])")
echo "[MAT-CI] 任务运行中 task_id=${TASK_ID}，每 5s 轮询..."

DEADLINE=$(( $(date +%s) + TIMEOUT_SEC ))
BACKOFF=5
while [[ $(date +%s) -lt $DEADLINE ]]; do
  sleep "$BACKOFF"
  if curl -fsS -H "X-API-Token: ${API_TOKEN}" "${SERVER_URL%/}/api/v1/ci/tasks/${TASK_ID}" -o "$TMP_BODY"; then
    BACKOFF=5
    STATUS=$(python3 -c "import json; print(json.load(open('$TMP_BODY'))['status'])")
    if [[ "$STATUS" == "FINISHED" || "$STATUS" == "CANCELLED" ]]; then
      cat "$TMP_BODY"
      grep -q '"risk_level": *"HIGH"' "$TMP_BODY" && exit 1 || exit 0
    fi
    echo "[MAT-CI] status=${STATUS}"
  else
    BACKOFF=$(( BACKOFF * 2 > 30 ? 30 : BACKOFF * 2 ))
  fi
done

echo "[MAT-CI] 轮询超时" >&2
exit 2
