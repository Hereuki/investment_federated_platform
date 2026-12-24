#!/usr/bin/env bash
# Contract case 23 of api/oversight-service.md (the barrier behind the gate) on a RUNNING
# platform, cell EU. It restarts oversight-service-eu with ROLE_GATE=off (checks/role-gate-off.yaml
# over the Compose files), runs phase case23 of checks/stack_check.py in portal-eu, and puts the
# service back with the plain Compose files (ROLE_GATE unset, so "on"). Run from the repository
# root, on a platform nobody else uses (the role gate is off for about a minute):
#
#   sh services/oversight-service/checks/case23_check.sh
#   COMPOSE="docker compose -p ifp-main" IFP_LOCAL_ROUTE=stub sh services/oversight-service/checks/case23_check.sh
#
# Pass the same IFP_LOCAL_ROUTE (and no ANTHROPIC_API_KEY) the platform was started with: the
# service is recreated with --no-deps, nothing else is touched.
#
# One line "ok" or "FAIL" per check; exit code 0 only when all are ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
cd "$root" || exit 1
SCRIPT="services/oversight-service/checks/stack_check.py"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
gate() { $COMPOSE exec -T oversight-service-eu printenv ROLE_GATE 2>/dev/null | tr -d '\r'; }
healthy() {
  local id; id="$($COMPOSE ps -q oversight-service-eu | head -n 1)"
  for _ in $(seq 1 60); do
    [ "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" 2>/dev/null)" = healthy ] && return 0
    sleep 2
  done
  return 1
}
signin() { $COMPOSE exec -T -e "STACK_USER=$1" portal-eu python - signin < "$SCRIPT" | tr -d '\r'; }

STELLA="$(signin stella.steward)" && CARL="$(signin carl.compliance)" && CORA="$(signin cora.compliance)" \
  && ROB="$(signin rob.risk)" || { echo "FAIL  the four people could not sign in"; exit 1; }
ok "stella.steward, carl.compliance, cora.compliance and rob.risk signed in through ifp-portal-eu"

$COMPOSE -f compose.yaml -f services/oversight-service/checks/role-gate-off.yaml up -d --no-deps oversight-service-eu >/dev/null 2>&1
healthy
check "oversight-service-eu recreated with ROLE_GATE=$(gate), healthy" sh -c "[ '$(gate)' = off ]"
out="$($COMPOSE exec -T -e "STELLA=$STELLA" -e "CARL=$CARL" -e "CORA=$CORA" -e "ROB=$ROB" portal-eu python - case23 \
  < "$SCRIPT" | tr -d '\r')"
printf '%s\n' "$out"
failures=$((failures + $(printf '%s\n' "$out" | grep -c '^FAIL')))
printf '%s\n' "$out" | grep -q '^ok    case 23: no restricted entity' || bad "case 23 did not reach its last check"

$COMPOSE up -d --no-deps oversight-service-eu >/dev/null 2>&1
healthy
check "oversight-service-eu put back with the plain Compose files: ROLE_GATE '$(gate)' (unset: on), healthy" sh -c "[ -z '$(gate)' ]"

echo
if [ "$failures" -eq 0 ]; then echo "case 23 on the running platform: all ok"; exit 0; fi
echo "case 23 on the running platform: $failures FAIL"
exit 1
