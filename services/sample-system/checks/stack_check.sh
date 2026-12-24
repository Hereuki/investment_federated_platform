#!/usr/bin/env bash
# The systems path on a RUNNING platform, EU cell: the sample system, api-door-eu (port 8090),
# session-service-eu (system sessions), systems-query-eu, and the barriers around them.
# Run from the repository root after the one command and the banner:
#
#   COMPOSE="docker compose -p ifp-main" sh services/sample-system/checks/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" ONLY="EDG-13 EDG-14 EDG-15" sh services/sample-system/checks/stack_check.sh
#
# The same script is the last step of services/sample-system/checks/l3.sh (throw-away project, no published
# port): there L3=1 is set, the host checks of port 8090 are skipped and the probe also makes
# tokens with the real session key (case "forged").
#
# What it does (one line "ok", "FAIL", "xfail" or "XPASS" per check):
#   door      api-door-eu runs the committed Caddyfile, hardened; published on 127.0.0.1:8090 only (D10)
#   EDG-13    the sample system's own loop: GET /v1/status inside sample-system-eu (bash, no Python),
#             last_round_ok and facts; and a whole round made by the probe through the door
#   EDG-14    through 127.0.0.1:8090 from the host (no credentials): paths of people, the portal,
#             Keycloak admin, ask-service: 404; the agents' query API with the system's own
#             session (probe D6): 404 not_found
#   EDG-15    from api-door-eu, of every service of the project only keycloak (the realm's token
#             path, network <cell>-id-systems), session-service-eu, systems-query-eu (network
#             <cell>-systems) and the client sample-system-eu (<cell>-systems-client) resolve
#   probe     the cases of services/sample-system/checks/probe.py: D1-D9, QRY-25, QRY-26, SES-14, SES-15, JKI-12
#             run as the sample system in a throw-away container of ifp/sample-system in the
#             network namespace of api-door-eu, with the sample system's own key folder (read-only)
#   audit     S3, QRY-25: session.opened with actor system:sample-dashboard and scope eu-public;
#             query.opened / query.closed of systems-query for the system's operations (aud.event)
#   JKI-12    the private folder of sys-sample-dashboard is mounted by sample-system-eu only
#   logs      the door's access log holds no header value (no token, no assertion)
#   US        EU-only scope: api-door-us is checked for health only (as the compose defines it)
#
# Every container it starts is removed (docker run --rm); nothing is published or written.
# Exit code 0 only when every counted check is ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
ONLY="${ONLY:-}"
L3="${L3:-}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
want() { [ -z "$ONLY" ] || case " $ONLY " in *" $1 "*) true;; *) false;; esac; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

id_of() { $COMPOSE ps -q "$1" 2>/dev/null | head -n 1; }
door="$(id_of api-door-eu)"
sample="$(id_of sample-system-eu)"
[ -n "$door" ] || { echo "FAIL  the platform is not running (no api-door-eu container)"; exit 1; }
[ -n "$sample" ] || { echo "FAIL  no sample-system-eu container"; exit 1; }
project="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$door")"

# probe <case...>: services/sample-system/checks/probe.py as the sample system, in the door's network namespace.
probe() {
  local image keys_volume secret extra=""
  image="$(docker inspect -f '{{.Config.Image}}' "$sample")"
  keys_volume="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/run/ifp/keys/own"}}{{.Name}}{{end}}{{end}}' "$sample")"
  secret="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$sample" | sed -n 's/^SYSTEM_CLIENT_SECRET=//p')"
  if [ -n "$L3" ]; then
    extra="--mount type=volume,src=$keys_volume,dst=/run/ifp/session-key,readonly,volume-subpath=private/session-service -e SESSION_KEY_FILE=/run/ifp/session-key/session.key"
  fi
  # shellcheck disable=SC2086
  docker run --rm -i --network "container:$door" --read-only --tmpfs /tmp --user 10001:10001 --cap-drop ALL \
    --security-opt no-new-privileges:true --memory 192m \
    --mount "type=volume,src=$keys_volume,dst=/run/ifp/keys/own,readonly,volume-subpath=private/sys-sample-dashboard" \
    --mount "type=volume,src=$keys_volume,dst=/run/ifp/keys/public,readonly,volume-subpath=public" \
    $extra \
    -e IFP_CELL=eu -e IFP_REGION=EU -e IFP_SERVICE=sys-sample-dashboard -e IFP_KEYS_DIR=/run/ifp/keys \
    -e IFP_LOG_LEVEL=warning -e DOOR_URL=http://localhost:8090 -e SYSTEM_CLIENT_ID=sys-sample-dashboard \
    -e "SYSTEM_CLIENT_SECRET=$secret" --entrypoint python "$image" - "$@" < "$here/probe.py"
}
# status <url> [curl options...]: the status code of a request from the host (000: no answer).
# The status line is read from the response (as in deploy/images/edge/checks/stack_check.sh), not
# with -o /dev/null: under MSYS_NO_PATHCONV=1 a native Windows curl cannot open /dev/null, exits 23
# after printing the code, and the code became "404000".
status() { local url="$1"; shift; curl -s -i --max-time 10 "$@" "$url" 2>/dev/null | head -n 1 | cut -d' ' -f2 | tr -d '\r' | grep . || echo 000; }

if want door; then
  step "door: the door that runs is the door that was tested"
  check "api-door-eu holds the committed Caddyfile" \
    sh -c "docker exec '$door' cat /etc/caddy/Caddyfile | tr -d '\r' | cmp -s - '$root/deploy/images/api-door/Caddyfile'"
  check "api-door-eu: uid 10001, read-only root, no capability, no new privileges" \
    sh -c "[ \"\$(docker inspect -f '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}' '$door')\" = '10001:10001 true [ALL] [no-new-privileges:true]' ]"
  check "api-door-eu is healthy" sh -c "[ \"\$(docker inspect -f '{{.State.Health.Status}}' '$door')\" = healthy ]"
  if [ -z "$L3" ]; then
    bindings="$(docker inspect -f '{{range $p, $b := .HostConfig.PortBindings}}{{range $b}}{{.HostIp}}:{{.HostPort}}->{{$p}} {{end}}{{end}}' "$door" | sed 's/ *$//')"
    check "D10 api-door-eu is published on 127.0.0.1:8090 only ($bindings)" [ "$bindings" = "127.0.0.1:8090->8090/tcp" ]
    check "D1 GET http://127.0.0.1:8090/healthz from the host -> 200" [ "$(status http://127.0.0.1:8090/healthz)" = 200 ]
  fi
fi

if want EDG-13; then
  step "EDG-13 the sample system gets a token and calls its two operations through the door"
  raw="$(docker exec "$sample" bash -c 'exec 3<>/dev/tcp/127.0.0.1/8000 && printf "GET /v1/status HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n" >&3 && cat <&3' 2>/dev/null | tr -d '\r' | sed '1,/^$/d')"
  echo "      | /v1/status: $raw"
  check "EDG-13 S2 sample-system-eu: its last round succeeded with facts" \
    sh -c "printf '%s' \"\$0\" | grep -q '\"last_round_ok\": *true' && ! printf '%s' \"\$0\" | grep -q '\"facts_last_round\": *0[,}]'" "$raw"
  probe round > "$TMP/round" 2>&1; code=$?
  sed 's/^/      /' "$TMP/round"
  check "EDG-13 a whole round made through the door by the probe" [ "$code" -eq 0 ]
fi

if want EDG-14; then
  step "EDG-14 through the door: the agents' query API paths, the portal, Keycloak admin, ask-service: 404"
  if [ -z "$L3" ]; then
    for path in /api/v1/me /api/v1/turns /admin/ /admin/master/console/ /realms/master/ \
                /realms/ifp/protocol/openid-connect/auth /readyz /session/v1/sessions /v1/turns /v1/sessions; do
      for method in GET POST; do
        code="$(status "http://127.0.0.1:8090$path" -X "$method")"
        check "EDG-14 $method :8090$path from the host -> $code" [ "$code" = 404 ]
      done
    done
  fi
  probe D4 D6 > "$TMP/edg14" 2>&1; code=$?
  sed 's/^/      /' "$TMP/edg14"
  check "EDG-14 the same paths and the agents' query API with the system's own session (probe D4, D6)" [ "$code" -eq 0 ]
fi

if want EDG-15; then
  step "EDG-15 from api-door-eu nothing but its upstreams and its client resolves"
  expected="keycloak sample-system-eu session-service-eu systems-query-eu"
  resolved=""
  for name in $($COMPOSE ps -a --services 2>/dev/null | sort); do
    [ "$name" = api-door-eu ] && continue
    case "$name" in image-*) continue;; esac
    if docker exec "$door" nslookup "$name" >/dev/null 2>&1; then resolved="$resolved $name"; fi
  done
  resolved="$(echo $resolved | tr ' ' '\n' | sort | tr '\n' ' ' | sed 's/ *$//')"
  echo "      | resolved from api-door-eu: $resolved"
  check "EDG-15 of every service of the project only: $expected (resolved: $resolved)" [ "$resolved" = "$expected" ]
  networks="$(docker inspect -f '{{range $n, $_ := .NetworkSettings.Networks}}{{$n}} {{end}}' "$door" | tr ' ' '\n' \
    | sed -n "s/^${project}_//p" | sort | tr '\n' ' ' | sed 's/ *$//')"
  check "EDG-15 the door's networks are exactly eu-id-systems eu-systems eu-systems-client eu-systems-door ($networks)" \
    [ "$networks" = "eu-id-systems eu-systems eu-systems-client eu-systems-door" ]
fi

if want probe; then
  step "probe: the cases of services/sample-system/checks/probe.py as the sample system"
  probe > "$TMP/probe" 2>&1; code=$?
  sed 's/^/      /' "$TMP/probe"
  check "probe: D1-D9, QRY-25, QRY-26, SES-14, SES-15, JKI-12${L3:+, forged tokens}" [ "$code" -eq 0 ]
fi

if want audit; then
  step "audit: the system's calls in the cell's audit trail (S3, QRY-25)"
  sql() { $COMPOSE exec -T audit-db-eu psql -U postgres -d audit -v ON_ERROR_STOP=1 -At -c "$1" 2>/dev/null | tr -d '\r'; }
  n="$(sql "SELECT count(*) FROM aud.event WHERE event_type = 'session.opened' AND actor = 'system:sample-dashboard' AND wall_scope = 'eu-public' AND fields->>'kind' = 'system'")"
  check "S3 SES-14 session.opened with actor system:sample-dashboard, scope eu-public: ${n:-none}" [ "${n:-0}" -gt 0 ]
  for operation in funds_by_domicile fund_regulation; do
    n="$(sql "SELECT count(*) FROM aud.event o JOIN aud.event c ON c.pair_of = o.event_id WHERE o.event_type = 'query.opened' AND o.service = 'systems-query' AND o.actor = 'system:sample-dashboard' AND o.operation = 'sys-sample-dashboard/$operation' AND c.event_type = 'query.closed' AND c.outcome = 'ok'")"
    check "QRY-25 query.opened/query.closed of systems-query for $operation, actor system:sample-dashboard: ${n:-none}" [ "${n:-0}" -gt 0 ]
  done
  n="$(sql "SELECT count(*) FROM aud.event WHERE actor = 'system:sample-dashboard' AND (wall_scope IS NOT NULL AND wall_scope <> 'eu-public')")"
  check "the system's events name no scope but eu-public: ${n:-none} others" [ "${n:-1}" = 0 ]
fi

if want JKI-12; then
  step "JKI-12 the sample system's private key folder"
  # The EU cell's key volume (the one sample-system-eu mounts): sample-system-us mounts the same
  # sub-path of the US cell's own volume, which is another identity's key.
  mounted=""
  eu_keys="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/run/ifp/keys/own"}}{{.Name}}{{end}}{{end}}' "$sample")"
  for id in $(docker ps -aq --filter "label=com.docker.compose.project=$project"); do
    if docker inspect -f '{{json .HostConfig.Mounts}}' "$id" | grep -Eq "\"Source\":\"$eu_keys\"[^}]*\"private/sys-sample-dashboard\""; then
      mounted="$mounted $(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")"
    fi
  done
  check "JKI-12 private/sys-sample-dashboard is mounted by sample-system-eu only (and read-only):$mounted" \
    sh -c "[ '$(echo $mounted)' = sample-system-eu ] && docker inspect -f '{{json .HostConfig.Mounts}}' '$sample' | grep -q '\"ReadOnly\":true'"
fi

if want logs; then
  step "logs: the door's access log"
  docker logs --tail 2000 "$door" > "$TMP/door.log" 2>&1
  check "the door's access log holds no token, assertion or secret" \
    sh -c "! grep -Eqi 'bearer |eyJ[A-Za-z0-9_-]{10,}|x-ifp-assertion\":|client_secret' '$TMP/door.log'"
  check "the door's access log has JSON lines with the status" grep -q '"status":' "$TMP/door.log"
fi

if want US; then
  step "US: EU-only scope"
  us="$(id_of api-door-us)"
  if [ -n "$us" ]; then
    echo "      | api-door-us: $(docker inspect -f '{{.State.Health.Status}}' "$us") (started as the compose defines it)"
  fi
  echo "xfail US systems path (port 8091, sample-system-us, systems-query-us): EU-only scope, not tested in this build"
fi

echo
if [ "$failures" -eq 0 ]; then echo "systems door on the running platform: all ok"; else echo "systems door on the running platform: $failures FAIL"; fi
exit $(( failures == 0 ? 0 : 1 ))
