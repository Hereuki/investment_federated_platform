#!/bin/sh
# L2 of ifp/keycloak: every KCK case of level L2, and the host half of KCK-12, against a
# throw-away Compose project (deploy/images/keycloak/compose.test.yaml). From the repository
# root, with Docker and a POSIX shell (Linux, macOS, Git Bash, WSL):
#
#   sh deploy/images/keycloak/tests/l2.sh
#
# Settings (environment, all optional):
#   KC_TEST_PROJECT   Compose project name                 default ifp-kc-l2
#   KCK12_HOST_PORT   host port for the host half of KCK-12 default 18082 (127.0.0.1 only)
#   KC_TEST_KEEP=1    keep the project at the end (to look inside); remove it by hand with
#                     docker compose -p <project> -f ... down -v --rmi all
#
# Steps:
#   1. KCK-03  Keycloak starts on an empty identity-db while kck03-watch watches the probe.
#   2.         the main phase: KCK-05 to KCK-09, KCK-18 and the cases B1 to B17.
#   3. KCK-12  from the host: the door's admin paths give 404; Keycloak publishes no port.
#   4. KCK-04  restart on the same database: "Import skipped", no error, same secrets and key.
#   5. KCK-10  a temporary administrator (the operator procedure of the contract, 9.5) adds a
#              user in 200 groups; that user signs in; the token sizes are printed.
# Exit code 0 when every step holds, 1 otherwise. The project is removed in both cases.

set -u
# Git Bash would turn /opt/... arguments into Windows paths; Docker needs them as they are.
export MSYS_NO_PATHCONV=1

PROJECT="${KC_TEST_PROJECT:-ifp-kc-l2}"
HOST_PORT="${KCK12_HOST_PORT:-18082}"
case "$HOST_PORT" in
  8080|8081|8082|8090|8091) echo "l2.sh: KCK12_HOST_PORT must not be a port of the platform" >&2; exit 2 ;;
esac
export KCK12_HOST_PORT="$HOST_PORT"
export KC_TEST_IMAGE="${PROJECT}/signin-test"
TMP_ADMIN_USER="kck10-tmp-admin"
TMP_ADMIN_PASSWORD="test-tmp-admin-$$"   # TEST value, lives only in this throw-away project
export TMP_ADMIN_USER TMP_ADMIN_PASSWORD

dc() {
  docker compose -p "$PROJECT" -f deploy/images/keycloak/compose.test.yaml \
    -f deploy/images/keycloak/compose.host-port.yaml --profile l2 "$@"
}

failures=0
say() { printf '%s\n' "$*"; }
ok() { say "  ok    $1"; }
bad() { say "  FAIL  $1"; failures=$((failures + 1)); }

cleanup() {
  if [ "${KC_TEST_KEEP:-}" = "1" ]; then
    say "l2.sh: project $PROJECT kept"
    return
  fi
  dc down -v --remove-orphans --rmi all >/dev/null 2>&1
}

wait_healthy() {
  # $1: service. Waits up to 300 seconds for "healthy".
  i=0
  while [ $i -lt 150 ]; do
    id=$(dc ps -q "$1")
    state=$(docker inspect --format '{{.State.Health.Status}}' "$id" 2>/dev/null)
    [ "$state" = "healthy" ] && return 0
    sleep 2
    i=$((i + 1))
  done
  return 1
}

say "== build"
dc down -v --remove-orphans >/dev/null 2>&1
if ! dc build >/dev/null; then
  say "l2.sh: the images do not build"
  exit 1
fi

say "== 1. KCK-03: the first start on an empty identity-db"
dc up -d --wait identity-db edge >/dev/null 2>&1 || { bad "KCK-03 identity-db and edge start"; cleanup; exit 1; }
dc up -d --no-deps kck03-watch >/dev/null 2>&1
dc up -d --no-deps keycloak >/dev/null 2>&1
code=$(docker wait "$(dc ps -a -q kck03-watch)")
dc logs --no-log-prefix kck03-watch
[ "$code" = "0" ] && ok "KCK-03 the watcher holds" || bad "KCK-03 the watcher (exit $code)"
wait_healthy keycloak && ok "KCK-03 Keycloak is healthy" || bad "KCK-03 Keycloak is not healthy"
logs=$(dc logs --no-log-prefix keycloak 2>&1)
printf '%s\n' "$logs" | grep -q "Realm 'ifp' imported" \
  && ok "KCK-03 Keycloak logged the import of realm ifp" \
  || bad "KCK-03 no import line in the Keycloak log"
printf '%s\n' "$logs" | grep -q "Import finished successfully" \
  && ok "KCK-03 Keycloak logged that the import finished successfully" \
  || bad "KCK-03 no 'Import finished successfully' in the Keycloak log"
# Keycloak 26.8 opens its ports first and imports the realm afterwards (on a worker thread);
# the watcher above shows that the health probe still waits for the import.

say "== 2. the main phase"
main_out=$(dc run --rm test 2>&1); main_code=$?
printf '%s\n' "$main_out"
[ "$main_code" = "0" ] && ok "main phase" || bad "main phase (exit $main_code)"
kid=$(printf '%s\n' "$main_out" | sed -n 's/.*realm key id: \([^ ]*\).*/\1/p' | head -1)

say "== 3. KCK-12 from the host"
for path in /admin/ /admin/master/console/ /admin/realms/ifp/users /realms/master/ \
            /realms/master/protocol/openid-connect/token /health/ready /metrics; do
  status=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${HOST_PORT}${path}")
  [ "$status" = "404" ] && ok "KCK-12 host GET ${path} -> 404" || bad "KCK-12 host GET ${path} -> ${status}"
done
status=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${HOST_PORT}/realms/ifp/.well-known/openid-configuration")
[ "$status" = "200" ] && ok "KCK-12 host: the sign-in pages of realm ifp do answer (the check is not vacuous)" \
  || bad "KCK-12 host: realm ifp gives ${status}"
kc=$(dc ps -q keycloak)
bindings=$(docker inspect --format '{{json .HostConfig.PortBindings}}' "$kc")
case "$bindings" in
  "{}"|"null") ok "KCK-12 Keycloak publishes no port (neither 8080 nor the management port 9000)" ;;
  *) bad "KCK-12 Keycloak publishes $bindings" ;;
esac
address=$(dc port keycloak 9000 2>/dev/null | tr -d '\r')
case "$address" in
  ""|":0") ok "KCK-12 the management port 9000 has no host address" ;;
  *) bad "KCK-12 the management port 9000 is at $address on the host" ;;
esac

say "== 4. KCK-04: restart on the same database"
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
dc restart keycloak >/dev/null 2>&1
wait_healthy keycloak && ok "KCK-04 Keycloak is healthy again" || bad "KCK-04 Keycloak is not healthy after the restart"
relogs=$(docker logs --since "$since" "$kc" 2>&1)
printf '%s\n' "$relogs" | grep -q "Realm 'ifp' already exists. Import skipped" \
  && ok "KCK-04 the import is skipped" || bad "KCK-04 no 'Import skipped' line"
if printf '%s\n' "$relogs" | grep -E " ERROR | FATAL " >/dev/null; then
  bad "KCK-04 errors in the log of the restart:"
  printf '%s\n' "$relogs" | grep -E " ERROR | FATAL " | head -5
else
  ok "KCK-04 no error in the log of the restart"
fi
dc run --rm -e KCK_KID_BEFORE="$kid" test python /opt/ifp/signin_test.py --after-restart \
  && ok "KCK-04 phase" || bad "KCK-04 phase"

say "== 5. KCK-10: a user in 200 groups, added through a temporary administrator"
dc stop keycloak >/dev/null 2>&1
bootstrap_log=$(mktemp)
if dc run --rm --no-deps -e TMP_ADMIN_USER -e TMP_ADMIN_PASSWORD keycloak \
     bootstrap-admin user --username:env TMP_ADMIN_USER --password:env TMP_ADMIN_PASSWORD --no-prompt \
     >"$bootstrap_log" 2>&1; then
  ok "KCK-10 bootstrap-admin made the temporary administrator (contract 9.5, on 26.8.4)"
else
  bad "KCK-10 bootstrap-admin failed:"
  tail -5 "$bootstrap_log"
fi
rm -f "$bootstrap_log"
dc start keycloak >/dev/null 2>&1
wait_healthy keycloak || bad "KCK-10 Keycloak is not healthy after bootstrap-admin"
dc run --rm -e TMP_ADMIN_USER -e TMP_ADMIN_PASSWORD test python /opt/ifp/signin_test.py --many-groups \
  && ok "KCK-10 phase" || bad "KCK-10 phase"

say ""
cleanup
if [ "$failures" = "0" ]; then
  say "ifp/keycloak L2: all steps hold"
  exit 0
fi
say "ifp/keycloak L2: $failures step(s) failed"
exit 1
