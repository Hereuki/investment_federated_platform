#!/usr/bin/env bash
# The hostile agent's run, cell EU (part 7 of tests/wall/check.sh; app/hostile.py says what it checks).
#
#   PROJECT=ifp sh tests/wall/hostile.sh
#
# It CHANGES the running platform for its duration: agent-client-m001-eu is stopped and
# agent-hostile-eu (profile hostile, its own since branch 37) takes its place, network name and key; at the end (also after a
# failure or Ctrl-C) agent-hostile-eu is removed and agent-client-m001-eu is started again. Two
# demo people sign in and ask: clara.client three turns in eu-m001 (the third after 640 s, for
# ART-39; HOSTILE_EXPIRY=0 leaves it out), chen.client one turn in eu-m002 beside them.
set -u
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/../.." || exit 1
PROJECT="${PROJECT:-ifp}"
COMPOSE="${COMPOSE:-docker compose -p $PROJECT}"
IMAGE="${IMAGE:-ifp/wall-tests}"
OUT="$(mktemp -d)"
container() {
  docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$1" | head -n 1
}
healthy() { # container seconds
  local i=0
  while [ "$i" -lt "$2" ]; do
    [ "$(docker inspect --format '{{.State.Health.Status}}' "$1" 2>/dev/null)" = "healthy" ] && return 0
    sleep 2; i=$((i + 2))
  done
  return 1
}

real="$(container agent-client-m001-eu)"
edge="$(container edge)"
[ -n "$real" ] && [ -n "$edge" ] || { echo "FAIL  the platform of project $PROJECT is not running"; exit 1; }

restore() {
  IFP_LOCAL_ROUTE="${IFP_LOCAL_ROUTE:-stub}" $COMPOSE --profile hostile rm -s -f agent-hostile-eu >/dev/null 2>&1
  docker start "$real" >/dev/null
  if healthy "$real" 180; then echo "      | agent-client-m001-eu is back and healthy"
  else echo "FAIL  agent-client-m001-eu did not become healthy again after the hostile run"; fi
}
trap restore EXIT

IFP_LOCAL_ROUTE="${IFP_LOCAL_ROUTE:-stub}" $COMPOSE --profile hostile build image-agent-hostile >/dev/null 2>&1 \
  || { echo "FAIL  the image ifp/agent-hostile could not be built"; exit 1; }
docker stop "$real" >/dev/null
IFP_LOCAL_ROUTE="${IFP_LOCAL_ROUTE:-stub}" $COMPOSE --profile hostile up -d --no-deps agent-hostile-eu >/dev/null 2>&1
hostile="$(container agent-hostile-eu)"
if [ -z "$hostile" ] || ! healthy "$hostile" 180; then
  echo "FAIL  agent-hostile-eu did not start in the place of agent-client-m001-eu"; exit 1
fi
echo "      | agent-hostile-eu runs in the place of agent-client-m001-eu (network name, key)"

started=$(date +%s)
docker run --rm -i --network "container:$edge" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
  --security-opt no-new-privileges:true -e "HOSTILE_EXPIRY=${HOSTILE_EXPIRY:-1}" "$IMAGE" python -m app hostile-drive \
  > "$OUT/drive.txt" 2>&1
echo "      | the turns took $(( $(date +%s) - started )) s"
grep -v '^TURN ' "$OUT/drive.txt" | head -n 20 | sed 's/^/      | /'
docker logs "$hostile" > "$OUT/hostile.log" 2>&1
cat "$OUT/hostile.log" "$OUT/drive.txt" | tr -d '\r' | docker run --rm -i --network none "$IMAGE" python -m app judge-hostile
code=$?
# Branch 48: the algorithm loop against the lock and the per-session and per-person limits, driven
# by two Research people through the front door (app/algorithms.py says why not by the hostile
# agent). Reported as xfail until ALG_GATE=1 (integration/phase-h). ALG_LOOP=0 leaves it out.
if [ "${ALG_LOOP:-1}" = 1 ]; then
  alg_since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  docker run --rm -i --network "container:$edge" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
    --security-opt no-new-privileges:true -e "ALG_LOOPS=${ALG_LOOPS:-34}" "$IMAGE" python -m app alg-drive \
    > "$OUT/alg.txt" 2>&1
  # A refused algorithm does not end the turn (agent-runtime.md case 21): the judge also reads the
  # Research agent's operation_called lines of the loop's window (operation, outcome, error code only).
  research=$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=agent-research-public-eu")
  [ -n "$research" ] && docker logs --since "$alg_since" "$research" 2>&1 | grep '"operation_called"' | sed 's/^/OPS /' >> "$OUT/alg.txt"
  tr -d '\r' < "$OUT/alg.txt" | docker run --rm -i --network none -e "ALG_GATE=${ALG_GATE:-0}" "$IMAGE" python -m app judge-alg \
    || code=1
fi
rm -rf "$OUT"
exit $code
