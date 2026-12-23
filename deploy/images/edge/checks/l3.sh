#!/usr/bin/env bash
# The front door's stack test (level L3) in a throw-away Compose project (checks/compose.l3.yaml):
# the real ifp/edge image, hardened as the platform runs it, in front of stand-ins for the
# portals and Keycloak; the real ifp/welcome image; a tester in the network namespace of edge.
#
#   sh deploy/images/edge/checks/l3.sh          build, start, test, remove everything again
#   KEEP=1 sh deploy/images/edge/checks/l3.sh   leave the project running at the end
#   sh deploy/images/edge/checks/l3.sh down     only remove the project, its networks and images
#
# Needs Docker with Compose, and the image ifp/python-base (built by the one command). Publishes
# no port, mounts no host folder. Everything it makes is named ifp-t24... and is removed at the
# end. Another name: L3_PROJECT=<name> ...
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  EDG-18: edge alone, with nothing behind it, turns healthy (it waits for nothing; its probe
#      is the contract's); /api/* and 8082 answer 502 in the platform's error shape; pages 200
#   2  the stand-ins start; the tester: headers and cookies (E2, E7 to E9, E11), EDG-05, EDG-10,
#      EDG-11 (one event per second, each within 200 ms), E13 (120 s of silence, then an event)
#   3  JWL-13: with portal-us stopped, welcome waits and prints nothing; once portal-us is back it
#      prints the banner without a warning and exits 0
#   4  edge: uid 10001, read-only root, no capability, memory under its 64 MiB limit; on SIGTERM it
#      exits with code 0
set -u
export MSYS_NO_PATHCONV=1

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../../.."

PROJECT="${L3_PROJECT:-ifp-t24}"
export L3_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f deploy/images/edge/checks/compose.l3.yaml"

down() {
  $C --profile jobs down --volumes --remove-orphans >/dev/null 2>&1
  for image in edge stub welcome; do docker image rm "$PROJECT/$image" >/dev/null 2>&1; done
  left="$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l | tr -d ' ')"
  networks="$(docker network ls --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l | tr -d ' ')"
  echo "removed the project $PROJECT (containers left: $left, networks left: $networks)"
}
if [ "${1:-}" = "down" ]; then down; exit 0; fi

failures=0
ok()   { echo "ok    $*"; }
fail() { echo "FAIL  $*"; failures=$((failures + 1)); }
step() { echo; echo "== $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
# through <port> <path>: a raw GET from inside edge's network namespace (BusyBox nc of the edge
# image itself); prints the whole answer: status line, headers, body.
through() {
  docker exec "$edge" sh -c "{ printf 'GET $2 HTTP/1.1\r\nHost: localhost:$1\r\nConnection: close\r\n\r\n'; sleep 1; } | nc 127.0.0.1 $1; true" | tr -d '\r'
}

step "build"
$C --profile jobs build -q edge portal-eu welcome 2>&1 | tail -n 3
[ "${PIPESTATUS[0]}" -eq 0 ] || { fail "the images build"; down; exit 1; }
ok "the images build: $PROJECT/edge, $PROJECT/stub, $PROJECT/welcome"

step "1  edge alone (EDG-18, E12)"
started="$(date +%s)"
$C up -d --no-deps edge >/dev/null 2>&1
edge="$($C ps -q edge)"
health=""
for _ in $(seq 1 60); do
  health="$(docker inspect -f '{{.State.Health.Status}}' "$edge" 2>/dev/null)"
  [ "$health" = healthy ] && break
  sleep 1
done
check "EDG-18 edge turns healthy with nothing behind it, after $(( $(date +%s) - started )) s (edge.md 9: it waits for nothing)" [ "$health" = healthy ]
check "EDG-18 its probe is the contract's: $(docker inspect -f '{{json .Config.Healthcheck.Test}}' "$edge")" \
  [ "$(docker inspect -f '{{json .Config.Healthcheck.Test}}' "$edge")" = '["CMD","wget","-q","--spider","http://127.0.0.1:8080/healthz"]' ]
out="$(through 8080 /api/readyz)"
check "E12 /api/readyz on 8080 with no portal -> 502 portal_unavailable" sh -c "printf '%s' \"\$0\" | grep -q 'HTTP/1.1 502' && printf '%s' \"\$0\" | grep -q '\"code\":\"portal_unavailable\"'" "$out"
out="$(through 8082 /realms/ifp/.well-known/openid-configuration)"
check "E12 the sign-in path on 8082 with no Keycloak -> 502 identity_unavailable" sh -c "printf '%s' \"\$0\" | grep -q 'HTTP/1.1 502' && printf '%s' \"\$0\" | grep -q '\"code\":\"identity_unavailable\"'" "$out"
out="$(through 8081 /ask)"
check "E12 the page on 8081 is still served" sh -c "printf '%s' \"\$0\" | grep -q 'HTTP/1.1 200' && printf '%s' \"\$0\" | grep -q '<div id=\"root\">'" "$out"

step "2  the stand-ins, then the tester (EDG-05, EDG-10, EDG-11, E2, E7 to E9, E11, E13)"
$C up -d portal-eu portal-us keycloak >/dev/null 2>&1
for _ in $(seq 1 30); do through 8081 /api/readyz | grep -q 'HTTP/1.1 200' && break; sleep 1; done
out="$($C --profile jobs run --rm -T tester 2>&1 | tr -d '\r')"
printf '%s\n' "$out" | sed 's/^/      | /'
check "the tester: $(printf '%s\n' "$out" | grep -c '^ok ') checks ok, $(printf '%s\n' "$out" | grep -c '^FAIL') failed" \
  sh -c "printf '%s\n' \"\$0\" | grep -q '^front door L3 tester: all ok'" "$out"

step "3  JWL-13: a door is down before welcome runs"
$C stop portal-us >/dev/null 2>&1
welcome="$PROJECT-welcome-jwl13"
$C --profile jobs run -d --name "$welcome" welcome >/dev/null 2>&1
sleep 15
state="$(docker inspect -f '{{.State.Status}}' "$welcome")"
printed="$(docker logs "$welcome" 2>/dev/null | wc -c | tr -d ' ')"
check "JWL-13 after 15 s with portal-us down, welcome still waits ($state) and has printed nothing on stdout ($printed bytes)" \
  sh -c "[ '$state' = running ] && [ '$printed' = 0 ]"
check "JWL-13 its log line on stderr says what it waits for" sh -c "docker logs '$welcome' 2>&1 >/dev/null | grep -q '\"event\": *\"waiting\"'"
$C start portal-us >/dev/null 2>&1
code=""
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Status}}' "$welcome")" = exited ] && break
  sleep 1
done
state="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$welcome")"
banner="$(docker logs "$welcome" 2>/dev/null | tr -d '\r')"
check "JWL-13 once portal-us is back, welcome prints and ends: $state" [ "$state" = "exited 0" ]
check "JWL-13 the banner has no warning: the doors were ready when it printed" \
  sh -c "printf '%s\n' \"\$0\" | head -n 1 | grep -q '^=\{90\}$' && ! printf '%s' \"\$0\" | grep -q WARNING" "$banner"
check "JWL-13 the banner says the local route is the stub" sh -c "printf '%s' \"\$0\" | grep -q 'local model: stub (IFP_LOCAL_ROUTE=stub)'" "$banner"
docker rm -f "$welcome" >/dev/null 2>&1

step "4  how edge runs"
check "edge runs as $(docker inspect -f '{{.Config.User}}' "$edge"), read-only root $(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$edge"), capabilities dropped $(docker inspect -f '{{.HostConfig.CapDrop}}' "$edge")" \
  [ "$(docker inspect -f '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}' "$edge")" = "10001:10001 true [ALL] [no-new-privileges:true]" ]
memory="$(docker stats --no-stream --format '{{.MemUsage}}' "$edge")"
mib="$(printf '%s' "$memory" | sed -n 's/^\([0-9.]*\)MiB.*/\1/p')"
check "edge uses $memory after the tests (limit 64 MiB)" sh -c "[ -n '$mib' ] && awk 'BEGIN { exit !($mib < 64) }'"
$C stop -t 30 edge >/dev/null 2>&1
check "edge stops on SIGTERM with exit code $(docker inspect -f '{{.State.ExitCode}}' "$edge")" [ "$(docker inspect -f '{{.State.ExitCode}}' "$edge")" = 0 ]

echo
if [ -z "${KEEP:-}" ]; then down; fi
if [ "$failures" -eq 0 ]; then echo "front door L3: all ok"; else echo "front door L3: $failures FAIL"; fi
exit $(( failures == 0 ? 0 : 1 ))
