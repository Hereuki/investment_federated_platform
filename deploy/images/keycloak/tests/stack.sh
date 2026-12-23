#!/bin/sh
# KCK cases of level L3 and L4, against the RUNNING platform. Start it first and wait for the
# welcome banner (docker compose up --build). Changes nothing in the platform. From the
# repository root, with Docker and a POSIX shell (Linux, macOS, Git Bash, WSL):
#
#   sh deploy/images/keycloak/tests/stack.sh
#
# Settings (environment, all optional):
#   IFP_PROJECT   the platform's Compose project  default ifp
#   IFP_KC_SECRET_PORTAL_EU, IFP_KC_SECRET_PORTAL_US, IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD
#                 when the platform was started with other client secrets than the demo ones
#
# KCK-12  from the host: the door gives 404 for the administration console and the master
#         realm; Keycloak publishes no port (nor the management port 9000); master has no user.
# KCK-13  from portal-eu: session-service-eu cannot be reached through Keycloak's networks.
# KCK-14  from an agent, query-api-eu, llm-gateway-eu: the name keycloak does not resolve.
# KCK-15  from containers other than keycloak: identity-db cannot be reached.
# KCK-17  every login printed by welcome signs in, with exactly that person's groups.
# KCK-16, KCK-11  through the portals (the real portal since branch 22).
#
# Scope of branch 09: the EU cell. The checks from inside containers use the EU cell's.
# Exit code 0 when every check holds (expected failures do not count), 1 otherwise.

set -u
# Git Bash would turn /opt/... arguments into Windows paths; Docker needs them as they are.
export MSYS_NO_PATHCONV=1

PROJECT="${IFP_PROJECT:-ifp}"
IMAGE="ifp-kc-stack/signin-test"
failures=0
say() { printf '%s\n' "$*"; }
ok() { say "  ok    $1"; }
bad() { say "  FAIL  $1"; failures=$((failures + 1)); }
dc() { docker compose -p "$PROJECT" "$@"; }

# A tiny Python run inside a platform container: connect to host:port, or only resolve a name.
# Prints "connected", "no-name", "refused", "no-route" or "timeout".
probe() {
  # $1 service, $2 host, $3 port ("" = resolve only)
  dc exec -T "$1" python -c "
import socket, sys
host, port = sys.argv[1], sys.argv[2]
try:
    infos = socket.getaddrinfo(host, int(port or 1), proto=socket.IPPROTO_TCP)
except socket.gaierror:
    print('no-name'); sys.exit()
if not port:
    print('resolved'); sys.exit()
s = socket.socket(infos[0][0], socket.SOCK_STREAM); s.settimeout(3)
try:
    s.connect(infos[0][4]); print('connected')
except ConnectionRefusedError:
    print('refused')
except socket.timeout:
    print('timeout')
except OSError:
    print('no-route')
" "$2" "$3" 2>/dev/null | tr -d '\r'
}

say "== build the test image"
docker build -q -f deploy/images/keycloak/Dockerfile --target signin-test -t "$IMAGE" . >/dev/null \
  || { say "stack.sh: the test image does not build"; exit 1; }
edge=$(dc ps -q edge)
[ -n "$edge" ] || { say "stack.sh: the platform ($PROJECT) is not running"; exit 1; }

say "== KCK-12 from the host"
for path in /admin/ /admin/master/console/ /admin/realms/ifp/users /realms/master/ \
            /realms/master/protocol/openid-connect/token /health/ready /metrics; do
  status=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8082${path}")
  [ "$status" = "404" ] && ok "KCK-12 host GET ${path} -> 404" || bad "KCK-12 host GET ${path} -> ${status}"
done
bindings=$(docker inspect --format '{{json .HostConfig.PortBindings}}' "$(dc ps -q keycloak)")
case "$bindings" in
  "{}"|"null") ok "KCK-12 Keycloak publishes no port (nor the management port 9000)" ;;
  *) bad "KCK-12 Keycloak publishes $bindings" ;;
esac
users=$(dc exec -T identity-db psql -U postgres -d keycloak -At -c \
  "select count(u.id) from realm r left join user_entity u on u.realm_id = r.id where r.name = 'master'" | tr -d '\r')
[ "$users" = "0" ] && ok "KCK-12 realm master has no user: nobody administers Keycloak" \
  || bad "KCK-12 realm master has $users user(s)"

say "== KCK-13: the portal and the session service meet Keycloak on different networks"
r=$(probe portal-eu session-service-eu 8000)
case "$r" in connected) bad "KCK-13 portal-eu reaches session-service-eu ($r)";; *) ok "KCK-13 portal-eu -> session-service-eu: $r";; esac
r=$(probe session-service-eu portal-eu 8000)
case "$r" in connected) bad "KCK-13 session-service-eu reaches portal-eu ($r)";; *) ok "KCK-13 session-service-eu -> portal-eu: $r";; esac
r=$(probe portal-eu keycloak 8080)
[ "$r" = "connected" ] && ok "KCK-13 portal-eu reaches keycloak (the check is not vacuous)" || bad "KCK-13 portal-eu -> keycloak: $r"

say "== KCK-14: no route to Keycloak from agents, query API, model gateway"
for service in agent-risk-m001-eu query-api-eu llm-gateway-eu; do
  r=$(probe "$service" keycloak "")
  [ "$r" = "no-name" ] && ok "KCK-14 $service cannot resolve keycloak" || bad "KCK-14 $service resolves keycloak ($r)"
done

say "== KCK-15: nobody but keycloak reaches identity-db"
for service in portal-eu session-service-eu ask-service-eu query-api-eu agent-risk-m001-eu; do
  r=$(probe "$service" identity-db 5432)
  case "$r" in connected|refused) bad "KCK-15 $service -> identity-db: $r";; *) ok "KCK-15 $service -> identity-db: $r";; esac
done

run_test() {
  docker run --rm -i --network "container:$edge" --read-only \
    -e IFP_KC_SECRET_PORTAL_EU="${IFP_KC_SECRET_PORTAL_EU:-demo-portal-eu-secret}" \
    -e IFP_KC_SECRET_PORTAL_US="${IFP_KC_SECRET_PORTAL_US:-demo-portal-us-secret}" \
    -e IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD="${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD:-demo-sample-dashboard-secret}" \
    -w /opt/ifp "$IMAGE" python /opt/ifp/stack_test.py "$@"
}

say "== KCK-17: the logins printed by welcome"
# The banner is welcome's stdout; its log lines go to stderr. "docker compose logs" merges the two
# streams in no fixed order (a log line can land inside the table), so only stdout is read.
docker logs "$(dc ps -a -q welcome | head -n 1)" 2>/dev/null | run_test --printed-logins && ok "KCK-17" || bad "KCK-17"

say "== KCK-16 and KCK-11 through the portal"
run_test --portal && ok "KCK-16, KCK-11" || bad "KCK-16, KCK-11"

docker image rm "$IMAGE" >/dev/null 2>&1
say ""
if [ "$failures" = "0" ]; then
  say "ifp/keycloak on the running platform: all checks hold"
  exit 0
fi
say "ifp/keycloak on the running platform: $failures check(s) failed"
exit 1
