#!/usr/bin/env bash
# Milestone S1, the first browser test (checks/s1_browser.mjs), on the running platform. Run from
# the repository root after the one command:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh deploy/images/edge/checks/s1_browser.sh
#   COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/s1_browser.sh
#
# 1. waits until `welcome` has ended and checks that it exited with code 0 (docker inspect:
#    "exited 0"; `docker compose wait` alone can return while the job is still "created");
# 2. reads the banner from welcome's stdout only (its log lines are on stderr) and takes the row
#    of the EU risk analyst (S1_USER, default rob.risk): password and working contexts as printed;
# 3. runs Chromium in a throw-away container of the Playwright image, in the network view of
#    `edge` (docker run --network container:<edge>): http://localhost:8080 is the EU portal, :8081
#    the US portal and :8082 the sign-in pages, exactly as for a person's browser on the host. The
#    script is fed on stdin; nothing is mounted, nothing is published, the container is removed.
#
# It changes what one sign-in and one turn change (a web session of rob.risk, signed out again;
# one conversation in his index; the turn's trail).
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
S1_USER="${S1_USER:-rob.risk}"
PLAYWRIGHT_VERSION="1.66.1"
IMAGE="mcr.microsoft.com/playwright:v${PLAYWRIGHT_VERSION}-noble"
here="$(cd "$(dirname "$0")" && pwd)"

edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }
welcome="$($COMPOSE ps -a -q welcome)"
[ -n "$welcome" ] || { echo "FAIL  no welcome container"; exit 1; }

# ---- 1. welcome has ended with code 0
state=""
for _ in $(seq 1 240); do
  state="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$welcome")"
  case "$state" in exited*|dead*) break ;; esac
  sleep 5
done
if [ "$state" = "exited 0" ]; then echo "ok    welcome: $state"; else echo "FAIL  welcome: $state"; exit 1; fi

# ---- 2. the printed login
banner="$(docker logs "$welcome" 2>/dev/null | tr -d '\r')"
row="$(printf '%s\n' "$banner" | awk -v user="$S1_USER" '
  / USER +PASSWORD +ROLE +CELLS +WORKING CONTEXTS/ { column = index($0, "WORKING CONTEXTS"); next }
  column && $1 == user { password = $2; contexts = substr($0, column); taking = 1; next }
  taking && substr($0, 1, column - 1) ~ /^ *$/ && length($0) >= column { contexts = contexts " " substr($0, column); next }
  taking { taking = 0 }
  END { if (password) print password "\t" contexts }')"
S1_PASSWORD="$(printf '%s' "$row" | cut -f1)"
S1_CONTEXTS="$(printf '%s' "$row" | cut -f2 | sed 's/; */;/g')"
if [ -n "$S1_PASSWORD" ]; then
  echo "ok    the banner prints $S1_USER with password $S1_PASSWORD and contexts: $S1_CONTEXTS"
else
  echo "FAIL  the banner has no row for $S1_USER"; exit 1
fi

# ---- 3. the browser
docker run --rm -i --network "container:$edge" --shm-size=512m --cap-drop ALL \
  --security-opt no-new-privileges:true --user pwuser -w /home/pwuser \
  -e S1_USER="$S1_USER" -e S1_PASSWORD="$S1_PASSWORD" -e S1_CONTEXTS="$S1_CONTEXTS" "$IMAGE" \
  sh -c "cat > s1.mjs && npm init -y >/dev/null 2>&1 && npm install --no-audit --no-fund --silent playwright@${PLAYWRIGHT_VERSION} >/dev/null 2>&1 && node s1.mjs" \
  < "$here/s1_browser.mjs" | tr -d '\r'
exit "${PIPESTATUS[0]}"
