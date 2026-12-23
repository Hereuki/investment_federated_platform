#!/usr/bin/env bash
# The hosted route in containers (level L2, branch 29), in a throw-away Compose project:
# compose.test.yaml (keys, opa, the stand-ins, the gateway) + compose.hosted.yaml (llm-egress,
# fake-anthropic, the gateway with ANTHROPIC_API_KEY=fake-key). No real key anywhere.
#
#   sh services/llm-gateway/checks/l2_hosted.sh          build, start, test, remove everything again
#   KEEP=1 sh services/llm-gateway/checks/l2_hosted.sh   leave the project running at the end
#   sh services/llm-gateway/checks/l2_hosted.sh down     only remove the project, its volumes and images
#
# Needs Docker with Compose only. Publishes no port, mounts no host folder. Everything it makes is
# named ifp-t29-gateway... and is removed at the end, by name (L2_PROJECT=<name> for another).
#
# Steps (one line "ok" or "FAIL" each; exit code 0 only when all are ok):
#   1  the hosted suite (pytest -m hosted in the runner): LLM-20, 21, 23, 25, 27, 28 (EU), 29
#   2  the barriers, from inside the containers: the gateway reaches the fake only through the
#      proxy (no direct route: api/llm-egress.md test 11); through the proxy another host is 403
#      (LLM-30); a container not on llm-out cannot reach the proxy (test 12)
#   3  LLM-16: the gateway restarted with an empty key: "not configured", the fake gets nothing
#   4  llm-egress and fake-anthropic: memory peak under their limits (64 and 96 MiB), no
#      volume declared, uid 10001 and read-only root; the key in no log line
#   5  stop: exit code 0 for llm-egress, fake-anthropic and the gateway
set -u
export MSYS_NO_PATHCONV=1   # Git Bash: do not rewrite /paths in arguments

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../.."

PROJECT="${L2_PROJECT:-ifp-t29-gateway}"
export L2_PROJECT="$PROJECT"
C="docker compose -p $PROJECT -f services/llm-gateway/compose.test.yaml -f services/llm-gateway/compose.hosted.yaml"
IMAGES="$PROJECT/test $PROJECT/fakes $PROJECT/llm-gateway $PROJECT/llm-egress $PROJECT/fake-anthropic $PROJECT/opa
$PROJECT/keys-init $PROJECT/volumes-init $PROJECT/python-base"

down() {
  $C --profile test down --volumes --remove-orphans >/dev/null 2>&1
  for image in $IMAGES; do docker image rm "$image" >/dev/null 2>&1; done
  left="$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  volumes="$(docker volume ls --filter "label=com.docker.compose.project=$PROJECT" -q | wc -l)"
  echo "removed the project $PROJECT (containers left: $left, volumes left: $volumes)"
}

if [ "${1:-}" = "down" ]; then down; exit 0; fi

failures=0
ok()   { echo "ok   $*"; }
fail() { echo "FAIL $*"; failures=$((failures + 1)); }
step() { echo; echo "== $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }
tests() {   # pytest -m <marker> in a new runner container
  $C --progress quiet --profile test run --rm --no-deps -T test python -m pytest -q -p no:cacheprovider -rs -m "$1"
}
healthy() {
  local service="$1" id status n=0
  while [ "$n" -lt 150 ]; do
    id="$($C ps -q "$service" 2>/dev/null | head -n 1)"
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$id" 2>/dev/null)"
    [ "$status" = "healthy" ] && return 0
    n=$((n + 1)); sleep 1
  done
  echo "$service is $status after 150 seconds"; return 1
}
cid() { $C ps -a -q "$1" | head -n 1; }
in_gateway() { docker exec -i "$(cid llm-gateway-eu)" python -; }

step "build and start"
down >/dev/null
if ! $C --progress quiet --profile test build; then echo "FAIL the images build"; exit 1; fi
ok "the images are built"
if ! $C --progress quiet up -d; then echo "FAIL the project starts"; $C logs --tail 40; [ "${KEEP:-0}" = "1" ] || down; exit 1; fi
for service in opa-eu session-service-eu audit-service-eu llm-egress-eu fake-anthropic-eu llm-gateway-eu; do
  check "$service is healthy" healthy "$service"
done
for image in llm-egress fake-anthropic; do
  check "$image declares no volume" test "$(docker image inspect "$PROJECT/$image" --format '{{json .Config.Volumes}}')" = "null"
done

step "1 the hosted suite"
check "LLM-20, 21, 23, 25, 27, 28 (EU), 29 over HTTP through llm-egress to fake-anthropic" tests hosted

step "2 the barriers"
out="$(printf '%s\n' \
  "import httpx" \
  "try:" \
  "    httpx.get('http://fake-anthropic:8000/healthz', timeout=5); print('reached')" \
  "except httpx.HTTPError as exc:" \
  "    print('refused', type(exc).__name__)" | in_gateway 2>&1)"
check "test 11: the gateway has no direct way to the fake (no shared network): $out" sh -c "printf '%s' \"\$1\" | grep -q '^refused'" _ "$out"
out="$(printf '%s\n' \
  "import httpx" \
  "c = httpx.Client(proxy='http://llm-egress-eu:8000', trust_env=False, timeout=10)" \
  "print(c.get('http://example.org/').status_code, c.get('http://fake-anthropic:8000/healthz').status_code)" \
  "try:" \
  "    c.get('https://example.org/'); print('tunnel')" \
  "except httpx.ProxyError:" \
  "    print('connect-refused')" | in_gateway 2>&1 | tr '\n' ' ')"
check "LLM-30: through llm-egress another host is 403, CONNECT to it refused, the fake 200: $out" test "$out" = "403 200 connect-refused "
out="$(docker exec "$(cid session-service-eu)" python -c "
import httpx
try:
    httpx.get('http://llm-egress-eu:8000/healthz', timeout=5); print('reached')
except httpx.HTTPError as exc:
    print('refused', type(exc).__name__)" 2>&1)"
check "test 12: a container not on llm-out cannot reach llm-egress: $out" sh -c "printf '%s' \"\$1\" | grep -q '^refused'" _ "$out"

step "3 LLM-16: no key"
T29_HOSTED_KEY="" $C --progress quiet up -d --no-deps --force-recreate llm-gateway-eu >/dev/null 2>&1
check "llm-gateway-eu is healthy without a key" healthy llm-gateway-eu
check "the key is empty in the container" test -z "$(docker exec "$(cid llm-gateway-eu)" printenv ANTHROPIC_API_KEY | tr -d '\r')"
check "LLM-16: hosted_configured false, the route local, the fake got nothing" tests no_key

step "4 the containers"
for service in llm-egress-eu fake-anthropic-eu; do
  id="$(cid "$service")"
  limit=67108864; [ "$service" = fake-anthropic-eu ] && limit=100663296
  peak="$(docker exec "$id" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
  check "$service: memory peak $(( ${peak:-0} / 1048576 )) MiB of $(( limit / 1048576 )); not killed" \
    test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt "$limit" -a "$(docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' "$id")" = "false 0"
  check "$service: uid 10001, read-only root" test "$(docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}}' "$id")" = "10001:10001 true"
done
logs="$($C logs --no-log-prefix llm-gateway-eu llm-egress-eu fake-anthropic-eu 2>/dev/null)"
check "the key 'fake-key' is in no log line of the gateway, the proxy or the fake" sh -c "! printf '%s' \"\$1\" | grep -q 'fake-key'" _ "$logs"
check "llm-egress logged its connections: host and port, never a path" \
  sh -c "printf '%s' \"\$1\" | grep '\"egress.connection\"' | grep -q '\"host\": \"fake-anthropic\"' && ! printf '%s' \"\$1\" | grep '\"egress.connection\"' | grep -q '/v1/messages'" _ "$logs"

step "5 stop"
for service in llm-egress-eu fake-anthropic-eu llm-gateway-eu; do
  $C stop "$service" >/dev/null 2>&1
  check "$service stops with exit code 0 ($(docker inspect --format '{{.State.ExitCode}}' "$(cid "$service")"))" \
    test "$(docker inspect --format '{{.State.ExitCode}}' "$(cid "$service")")" = "0"
done

echo
if [ "${KEEP:-0}" = "1" ]; then
  echo "the project $PROJECT is left running (KEEP=1); remove it with: $0 down"
else
  down
fi
if [ "$failures" -eq 0 ]; then echo "llm-gateway L2 hosted (branch 29): all steps ok"; exit 0; fi
echo "llm-gateway L2 hosted (branch 29): $failures step(s) FAIL"
exit 1
