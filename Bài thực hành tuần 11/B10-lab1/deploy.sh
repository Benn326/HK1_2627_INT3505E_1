#!/usr/bin/env bash
set -euo pipefail

SHA="${1:?Usage: $0 <git_sha>}"
IMAGE_REPO="${IMAGE_REPO:-ghcr.io/benn326/hk1_2627_int3505e_1}"
CONTAINER_NAME="${CONTAINER_NAME:-b10-api}"
PORT="${PORT:-8000}"
NEW_IMAGE="${IMAGE_REPO}:${SHA}"

# Lưu image hiện tại để rollback nếu cần
PREV_IMAGE="$(docker inspect --format='{{.Config.Image}}' "${CONTAINER_NAME}" 2>/dev/null || true)"

echo "[1/4] Pulling ${NEW_IMAGE}..."
docker pull "${NEW_IMAGE}"

echo "[2/4] Stopping old container (if any)..."
docker rm -f "${CONTAINER_NAME}" 2>/dev/null || true

echo "[3/4] Starting new container on port ${PORT}..."
docker run -d --name "${CONTAINER_NAME}" --restart unless-stopped \
  -p "${PORT}:8000" "${NEW_IMAGE}"

echo "[4/4] Checking readiness at http://127.0.0.1:${PORT}/readyz..."
for i in $(seq 1 10); do
  if curl -fsS "http://127.0.0.1:${PORT}/readyz" >/dev/null; then
    echo "Deploy OK: ${NEW_IMAGE}"
    exit 0
  fi
  sleep 2
done

echo "Readiness check FAILED! Rolling back..."
docker rm -f "${CONTAINER_NAME}" 2>/dev/null || true

if [ -n "${PREV_IMAGE}" ]; then
  echo "Restoring previous image: ${PREV_IMAGE}"
  docker run -d --name "${CONTAINER_NAME}" --restart unless-stopped \
    -p "${PORT}:8000" "${PREV_IMAGE}"
else
  echo "No previous image to rollback to."
fi

exit 1
