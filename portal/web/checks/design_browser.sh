#!/usr/bin/env bash
# Branch 38 in a real browser, on the running platform (checks/design_browser.mjs): the screens in
# the new look, light and dark, saved as screenshots for the owner (not committed), and every
# request of the page listed (nothing from another site). Run from the repository root after the
# one command (IFP_LOCAL_ROUTE=stub) and the welcome banner, with a realm imported by this branch's
# Keycloak image (the login theme "ifp" is the realm's loginTheme; an older identity volume keeps
# the realm it imported first):
#
#   sh portal/web/checks/design_browser.sh
#   COMPOSE="docker compose -p ifp-main" SCREENSHOTS=/some/folder sh portal/web/checks/design_browser.sh
#
# As slice_browser.sh: Chromium in a throw-away container of the Playwright image, in the network
# view of `edge`, so localhost:8080 and :8082 are the front door as for a person on the host. The
# script is fed on stdin; the screenshot folder (default: a new folder under the system's temporary
# folder) is the only mount; nothing is published; the container is removed afterwards.
#
# It changes what two sign-ins, one turn and one pin change (web sessions of rob.risk and
# carl.compliance, signed out again; one conversation and one pin in rob.risk's index).
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
PLAYWRIGHT_VERSION="1.66.1"
IMAGE="mcr.microsoft.com/playwright:v${PLAYWRIGHT_VERSION}-noble"
here="$(cd "$(dirname "$0")" && pwd)"
out="${SCREENSHOTS:-$(mktemp -d "${TMPDIR:-/tmp}/ifp-design-XXXXXX")}"
mkdir -p "$out" && chmod 0777 "$out"
mount_dir="$(cd "$out" && (pwd -W 2>/dev/null || pwd))"

edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }

docker run --rm -i --network "container:$edge" --shm-size=512m --cap-drop ALL \
  --security-opt no-new-privileges:true --user pwuser -w /home/pwuser -v "$mount_dir:/out" -e OUT=/out "$IMAGE" \
  sh -c "cat > design.mjs && npm init -y >/dev/null 2>&1 && npm install --no-audit --no-fund --silent playwright@${PLAYWRIGHT_VERSION} >/dev/null 2>&1 && node design.mjs" \
  < "$here/design_browser.mjs" | tr -d '\r'
status="${PIPESTATUS[0]}"
echo "screenshots: $out"
exit "$status"
