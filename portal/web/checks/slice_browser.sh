#!/usr/bin/env bash
# The slice in a real browser, on the running platform (checks/slice_browser.mjs). Run from the
# repository root after the one command (IFP_LOCAL_ROUTE=stub) and the welcome banner:
#
#   sh portal/web/checks/slice_browser.sh
#   COMPOSE="docker compose -p ifp-main" sh portal/web/checks/slice_browser.sh
#
# Chromium runs in a throw-away container of the Playwright image, in the network view of `edge`
# (docker run --network container:<edge>): http://localhost:8080 is the EU portal, :8081 the US
# portal and :8082 the sign-in pages, exactly as for a person's browser on the host. The script is
# fed on stdin; nothing is mounted, nothing is published, the container is removed afterwards.
# The Playwright package of the same version as the image is installed inside the container.
#
# It changes what one sign-in and one turn change (a web session of rob.risk, signed out again;
# one conversation in his index; the turn's trail).
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
PLAYWRIGHT_VERSION="1.66.1"
IMAGE="mcr.microsoft.com/playwright:v${PLAYWRIGHT_VERSION}-noble"
here="$(cd "$(dirname "$0")" && pwd)"

edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }

docker run --rm -i --network "container:$edge" --shm-size=512m --cap-drop ALL \
  --security-opt no-new-privileges:true --user pwuser -w /home/pwuser "$IMAGE" \
  sh -c "cat > slice.mjs && npm init -y >/dev/null 2>&1 && npm install --no-audit --no-fund --silent playwright@${PLAYWRIGHT_VERSION} >/dev/null 2>&1 && node slice.mjs" \
  < "$here/slice_browser.mjs" | tr -d '\r'
exit "${PIPESTATUS[0]}"
