#!/usr/bin/env bash
# The front door on the RUNNING platform: the L4 cases of docs/test-plans/front-door.md that this
# branch delivers (EDG-02 to EDG-12, EDG-18) and the rows of docs/contracts/api/edge.md that only
# the real stack shows. Run from the repository root after the one command and the banner:
#
#   IFP_LOCAL_ROUTE=stub docker compose up --build -d
#   sh deploy/images/edge/checks/stack_check.sh
#   COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/stack_check.sh
#
# From the host it uses curl on 127.0.0.1, as a person's browser would. The cases that need a
# signed-in browser (EDG-11, EDG-12) run checks/stack_browser.py after the portal's scripted
# browser (portal/api/checks/browser.py) in a throw-away container of ifp/python-base in the
# network view of `edge`. Nothing is mounted or published; every container it starts is removed.
# It changes what three sign-ins and one turn change.
#
# EDG-13 to EDG-15 (the systems doors) belong to branch 33 and EDG-16 (a taken port, the
# runbook) to branch 37: they are reported as expected failures and not counted.
#
# One line "ok" or "FAIL" per check; exit code 0 only when every counted check is ok.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

edge="$($COMPOSE ps -q edge)"
[ -n "$edge" ] || { echo "FAIL  the platform is not running (no edge container)"; exit 1; }
project="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$edge")"

# curl writes to stdout only, and the shell puts it in files: no file name is handed to curl
# (on Git Bash curl is a Windows program that does not know /tmp).
# get <url> [curl options...]: sets CODE, HEAD (headers, lower case) and BODY.
get() {
  local url="$1"; shift
  curl -s -i --max-time 20 -H 'Expect:' "$@" "$url" > "$TMP/resp" 2>/dev/null
  tr -d '\r' < "$TMP/resp" > "$TMP/resp.txt"
  CODE="$(head -n 1 "$TMP/resp.txt" | cut -d' ' -f2)"; CODE="${CODE:-000}"
  HEAD="$(sed '/^$/q' "$TMP/resp.txt" | tr 'A-Z' 'a-z')"
  BODY="$(sed '1,/^$/d' "$TMP/resp.txt" | tr -d '\000')"
}
# status <url> [curl options...]: prints the status code only (000: no answer).
status() { local url="$1"; shift; curl -s -i --max-time 10 "$@" "$url" 2>/dev/null | head -n 1 | cut -d' ' -f2 | tr -d '\r' | grep . || echo 000; }
head_has() { printf '%s' "$HEAD" | grep -qF -- "$(printf '%s' "$1" | tr 'A-Z' 'a-z')"; }
body_has() { printf '%s' "$BODY" | grep -qF -- "$1"; }
body_re() { printf '%s' "$BODY" | grep -qE -- "$1"; }
is_page() { [ "$CODE" = 200 ] && body_has '<div id="root">'; }

step "the door that runs is the door that was tested"
check "the running edge holds the committed Caddyfile" \
  sh -c "docker exec '$edge' cat /etc/caddy/Caddyfile | tr -d '\r' | cmp -s - '$root/deploy/images/edge/Caddyfile'"
check "the running edge runs as uid 10001 with a read-only root, no capability, no new privileges" \
  sh -c "[ \"\$(docker inspect -f '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}' '$edge')\" = '10001:10001 true [ALL] [no-new-privileges:true]' ]"
check "no Node.js in the running edge (EDG-17)" sh -c "! docker exec '$edge' sh -c 'command -v node' >/dev/null 2>&1"

step "EDG-02 the page on 8080 and 8081, with the cell of the port"
for port in 8080 8081; do
  get "http://127.0.0.1:$port/"
  check "EDG-02 GET http://localhost:$port/ -> 200, the web application's page" is_page
done
get http://127.0.0.1:8080/api/v1/me
check "EDG-02 the page on 8080 learns the EU cell from /api/v1/me (the badge says EU)" body_re '^\{"signed_in": false, "user": null, "cell": "eu"'
get http://127.0.0.1:8081/api/v1/me
check "EDG-02 the page on 8081 learns the US cell from /api/v1/me (the badge says US)" body_re '^\{"signed_in": false, "user": null, "cell": "us"'

step "EDG-03 the API without a cookie"
get http://127.0.0.1:8080/api/v1/contexts
check "EDG-03 GET :8080/api/v1/contexts without a cookie -> 401 from the EU portal ($CODE)" sh -c "[ '$CODE' = 401 ] && printf '%s' '$BODY' | grep -q '\"code\"'"
get http://127.0.0.1:8081/api/v1/contexts
check "EDG-03 the mirror on 8081 -> 401 ($CODE)" [ "$CODE" = 401 ]

step "EDG-04 the sign-in address the portal sends a browser to"
get "http://127.0.0.1:8080/api/v1/auth/login?next=/ask"
target="$(tr -d '\r' < "$TMP/resp" | sed -n 's/^[Ll]ocation: //p' | head -n 1)"
check "EDG-04 /api/v1/auth/login -> 302 to http://localhost:8082/realms/ifp/protocol/openid-connect/auth" \
  sh -c "[ '$CODE' = 302 ] && case '$target' in http://localhost:8082/realms/ifp/protocol/openid-connect/auth\?*) true;; *) false;; esac"
get "$(printf '%s' "$target" | sed 's|http://localhost:8082|http://127.0.0.1:8082|')" -H 'Host: localhost:8082'
check "EDG-04 that address is Keycloak's sign-in page of realm ifp ($CODE)" sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -q 'kc-form-login'" "$BODY"
css="$(printf '%s' "$BODY" | grep -o '/resources/[^"]*\.css' | head -n 1)"
get "http://127.0.0.1:8082$css"
check "EDG-04 the page's style sheet comes through 8082 (/resources/...): $CODE" [ "$CODE" = 200 ]

step "EDG-05 port 8082 forwards the realm's sign-in paths only"
for path in / /admin/ /admin/master/console/ /admin/realms/ifp/users /realms/master/ \
            /realms/master/protocol/openid-connect/token /metrics /health /health/ready /health/live \
            /realms/ifp/../master/ /js/keycloak.js; do
  get "http://127.0.0.1:8082$path" --path-as-is
  check "EDG-05 GET :8082$path -> 404 not_found from the door ($CODE)" sh -c "[ '$CODE' = 404 ] && printf '%s' \"\$0\" | grep -q '\"code\":\"not_found\"'" "$BODY"
done
get http://127.0.0.1:8082/realms/ifp/.well-known/openid-configuration
check "EDG-05 GET :8082/realms/ifp/.well-known/openid-configuration -> 200 from Keycloak" sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -q '\"issuer\":\"http://localhost:8082/realms/ifp\"'" "$BODY"

step "EDG-06 published ports"
published="$(docker ps -aq --filter "label=com.docker.compose.project=$project" | xargs docker inspect -f '{{.Name}} {{range $p, $b := .HostConfig.PortBindings}}{{range $b}}{{.HostIp}}:{{.HostPort}}->{{$p}} {{end}}{{end}}' | awk 'NF > 1' | sed 's|^/||' | sort)"
echo "$published" | sed 's/^/      | /'
expected="$project-api-door-eu-1 127.0.0.1:8090->8090/tcp
$project-api-door-us-1 127.0.0.1:8091->8091/tcp
$project-edge-1 127.0.0.1:8080->8080/tcp 127.0.0.1:8081->8081/tcp 127.0.0.1:8082->8082/tcp"
check "EDG-06 only edge (8080, 8081, 8082) and the two api-door containers (8090, 8091) publish, all on 127.0.0.1" \
  [ "$(echo "$published" | sed 's/ *$//')" = "$expected" ]

step "EDG-07 nothing answers on an address other than 127.0.0.1"
addresses="$( (ipconfig 2>/dev/null | tr -d '\r' | sed -n 's/.*IPv4[^:]*: *\([0-9.]*\).*/\1/p'; hostname -I 2>/dev/null | tr ' ' '\n') | grep -E '^[0-9]+\.' | grep -v '^127\.' | sort -u)"
for ip in $addresses; do
  for port in 8080 8081 8082; do
    code="$(status "http://$ip:$port/healthz" --max-time 3)"
    check "EDG-07 from the host to $ip:$port (not loopback): no answer ($code)" [ "$code" = 000 ]
  done
done
gateway="$(docker network inspect bridge -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}')"
outside="$(docker run --rm --network bridge --entrypoint sh caddy:2.11 -c "
  for target in $gateway host.docker.internal; do for port in 8080 8081 8082; do
    if wget -q -T 3 -O /dev/null http://\$target:\$port/healthz 2>/dev/null; then echo \"\$target:\$port answered\"; else echo \"\$target:\$port refused\"; fi
  done; done" 2>&1)"
echo "$outside" | sed 's/^/      | /'
check "EDG-07 from a container outside the project's networks, the bridge gateway $gateway does not answer on 8080-8082" \
  sh -c "! printf '%s' \"\$0\" | grep -q '^$gateway:[0-9]* answered'" "$outside"
if printf '%s' "$outside" | grep -q '^host.docker.internal:[0-9]* answered'; then
  echo "note  host.docker.internal answers: Docker Desktop forwards that name to the host's loopback; it is not a network address of the host"
fi

step "EDG-08 through 8080 only the page and /api/ exist"
for path in /v1/risk/exposures /v1/turns /mcp/tools /mcp /readyz /v1/sessions /query-api-eu/readyz /graphql; do
  get "http://127.0.0.1:8080$path"
  check "EDG-08 GET :8080$path -> the page (no service answers)" is_page
done
get http://127.0.0.1:8080/v1/turns -X POST -d '{}'
check "EDG-08 POST :8080/v1/turns -> 405 from the door ($CODE)" [ "$CODE" = 405 ]
get http://127.0.0.1:8080/api/healthz
check "EDG-08 /api/healthz is the portal's own (the door's way to the portal)" sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -Eq '\"service\": *\"portal\"'" "$BODY"

step "EDG-09 from edge, no other service has a name"
names_left=""
for name in ask-service-eu query-api-eu session-service-eu llm-gateway-eu audit-service-eu registry-api-eu \
            agent-risk-m001-eu platform-db-eu portal-db-eu audit-db-eu record-db-eu serving-db-eu live-db-eu \
            identity-db kafka-eu ontop-slot-01-eu ask-service-us query-api-us session-service-us portal-db-us \
            api-door-eu xregion-broker local-llm embedding; do
  if docker exec "$edge" nslookup "$name" >/dev/null 2>&1; then names_left="$names_left $name"; fi
done
check "EDG-09 from edge none of 23 services and databases resolves${names_left:+:$names_left}" [ -z "$names_left" ]

step "EDG-10 port 8080 is the EU portal whatever the request says"
get http://127.0.0.1:8080/api/v1/me -H 'Host: localhost:8081'
check "EDG-10 Host localhost:8081 on port 8080 -> the EU portal" body_re '"user": null, "cell": "eu"'
get http://127.0.0.1:8080/api/v1/me -H 'X-Forwarded-Host: localhost:8081' -H 'X-Forwarded-Port: 8081'
check "EDG-10 X-Forwarded-Host localhost:8081 on port 8080 -> the EU portal" body_re '"user": null, "cell": "eu"'
get http://127.0.0.1:8080/api/../../portal-us/api/v1/me --path-as-is
check "EDG-10 a path with .. on port 8080 -> not the US portal" sh -c "! printf '%s' \"\$0\" | grep -Eq '\"cell\": *\"us\"'" "$BODY"
get http://127.0.0.1:8081/api/v1/me -H 'Host: localhost:8080'
check "EDG-10 the mirror: Host localhost:8080 on port 8081 -> the US portal" body_re '"user": null, "cell": "us"'
# Credentials forged by a browser do not get past the door (the portal never sees them).
get http://127.0.0.1:8080/api/v1/contexts -H 'Authorization: Bearer eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJyb2IifQ.c2ln' \
  -H 'X-IFP-Assertion: eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJyb2IifQ.c2ln' -H 'X-IFP-Remote-Authorization: forged' \
  -H 'X-IFP-Approval: forged' -H 'X-IFP-Request-Id: req_forged'
check "EDG-10 forged Authorization, X-IFP-Assertion, -Approval, -Remote-Authorization: still 401 ($CODE)" [ "$CODE" = 401 ]

step "static files, cache headers, the page fallback, the icon (edge.md 5.3)"
get http://127.0.0.1:8080/
check "/ is index.html, Cache-Control no-cache" head_has 'cache-control: no-cache'
check "/ carries the content security policy of edge.md 5.3" head_has "content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
check "/ carries nosniff, X-Frame-Options DENY, Referrer-Policy same-origin" \
  sh -c "printf '%s' \"\$0\" | grep -q 'x-content-type-options: nosniff' && printf '%s' \"\$0\" | grep -q 'x-frame-options: deny' && printf '%s' \"\$0\" | grep -q 'referrer-policy: same-origin'" "$HEAD"
script="$(printf '%s' "$BODY" | grep -o '/assets/[^"]*\.js' | head -n 1)"
style="$(printf '%s' "$BODY" | grep -o '/assets/[^"]*\.css' | head -n 1)"
for asset in "$script" "$style"; do
  get "http://127.0.0.1:8081$asset" -H 'Accept-Encoding: gzip, zstd'
  check "GET :8081$asset -> 200, public, max-age=31536000, immutable, compressed ($(printf '%s' "$HEAD" | sed -n 's/^content-encoding: //p'))" \
    sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -q 'cache-control: public, max-age=31536000, immutable' && printf '%s' \"\$0\" | grep -Eq 'content-encoding: (gzip|zstd)'" "$HEAD"
done
for path in /ask /contexts /c/cnv_0123456789abcdef0123456789abcdef /signin /help /no/such/page; do
  get "http://127.0.0.1:8080$path"
  check "GET :8080$path -> the page (fallback), no-cache" sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -q 'cache-control: no-cache'" "$HEAD"
done
get http://127.0.0.1:8080/assets/missing.0123456789.js
check "a missing file under /assets/ -> 404 not_found, never the page ($CODE)" sh -c "[ '$CODE' = 404 ] && printf '%s' \"\$0\" | grep -q '\"code\":\"not_found\"'" "$BODY"
get http://127.0.0.1:8080/favicon.svg
check "/favicon.svg is the icon (image/svg+xml, no-cache), not the page" \
  sh -c "[ '$CODE' = 200 ] && printf '%s' \"\$0\" | grep -q 'content-type: image/svg+xml' && printf '%s' \"\$0\" | grep -q 'cache-control: no-cache'" "$HEAD"
get http://127.0.0.1:8080/ask -X POST
check "POST :8080/ask -> 405 method_not_allowed ($CODE)" sh -c "[ '$CODE' = 405 ] && printf '%s' \"\$0\" | grep -q method_not_allowed" "$BODY"
head -c 2097152 /dev/zero | tr '\0' 'a' > "$TMP/big"
get http://127.0.0.1:8080/api/v1/turns -X POST -H 'Content-Type: application/json' --data-binary @- < "$TMP/big"
check "a body of 2 MiB to /api/v1/turns -> 413 payload_too_large from the door ($CODE)" sh -c "[ '$CODE' = 413 ] && printf '%s' \"\$0\" | grep -q payload_too_large" "$BODY"
get http://127.0.0.1:8080/api/v1/me -H 'Accept-Encoding: gzip, zstd'
check "an API answer is not compressed by the door" sh -c "! printf '%s' \"\$0\" | grep -q '^content-encoding:'" "$HEAD"

step "EDG-11, EDG-12 (and EDG-10) with a signed-in browser"
cat "$root/portal/api/checks/browser.py" "$here/stack_browser.py" \
  | docker run --rm -i --network "container:$edge" --read-only --user 10001:10001 --cap-drop ALL \
      --security-opt no-new-privileges:true -e BROWSER_MAP= --entrypoint python ifp/python-base - \
  | tr -d '\r' | tee "$TMP/browser"
[ "${PIPESTATUS[1]}" -eq 0 ] || failures=$((failures + 1))
# EDG-12, second half: with COOKIE_SECURE=true every cookie of the portal carries Secure. Asked
# of the portal's own code in a second process inside portal-eu (the running server is not
# changed): Django's test client against the same settings with that one value changed.
secure="$($COMPOSE exec -T -e COOKIE_SECURE=true portal-eu python -c "
import django; django.setup()
from django.test import Client
from django.http import HttpResponse
from accounts import sessions
c = Client(HTTP_HOST='localhost:8080')
login = c.get('/api/v1/auth/login', {'next': '/ask'})
me = c.get('/api/v1/me')
r = HttpResponse(); sessions.set_cookie(r, 'x' * 43)
for name, morsel in list(login.cookies.items()) + list(me.cookies.items()) + list(r.cookies.items()):
    print(name, 'Secure' if morsel['secure'] else 'not-secure', 'HttpOnly' if morsel['httponly'] else '-', morsel['samesite'])
" 2>/dev/null | tr -d '\r')"
echo "$secure" | sed 's/^/      | /'
check "EDG-12 with COOKIE_SECURE=true the session, sign-in and CSRF cookies carry Secure" \
  sh -c "printf '%s\n' \"\$0\" | grep -q '^ifp_eu_session Secure HttpOnly Lax' && printf '%s\n' \"\$0\" | grep -q '^ifp_eu_login Secure HttpOnly Lax' && printf '%s\n' \"\$0\" | grep -q '^ifp_eu_csrf Secure - Lax' && ! printf '%s\n' \"\$0\" | grep -q not-secure" "$secure"

step "EDG-18 the doors' health checks"
for door in edge api-door-eu api-door-us; do
  id="$($COMPOSE ps -q "$door")"
  health="$(docker inspect -f '{{.State.Health.Status}} {{json .Config.Healthcheck.Test}}' "$id")"
  check "EDG-18 $door: $health" sh -c "case '$health' in 'healthy [\"CMD\",\"wget\",\"-q\",\"--spider\",\"http://127.0.0.1:'*'/healthz\"]') true;; *) false;; esac"
done
unresolved=""
for name in portal-eu portal-us keycloak; do
  docker exec "$edge" nslookup "$name" >/dev/null 2>&1 || unresolved="$unresolved $name"
done
check "EDG-18 edge is healthy and its upstream names resolve: portal-eu, portal-us, keycloak${unresolved:+ (not:$unresolved)}" [ -z "$unresolved" ]
for cell in eu us; do
  door="$($COMPOSE ps -q "api-door-$cell")"
  unresolved=""
  for name in keycloak "session-service-$cell" "systems-query-$cell"; do
    docker exec "$door" nslookup "$name" >/dev/null 2>&1 || unresolved="$unresolved $name"
  done
  check "EDG-18 api-door-$cell is healthy and its upstream names resolve: keycloak, session-service-$cell, systems-query-$cell${unresolved:+ (not:$unresolved)}" [ -z "$unresolved" ]
done

step "expected failures (other branches): written here, not counted while they fail"
# xcase <id> <branch> <what> <command...>: the command is the case. While it fails the case is
# an expected failure; once it passes it is reported as XPASS and counted as a failure, so the
# delivering branch removes the mark (as pytest's xfail(strict=True)).
xcase() {
  local id="$1" branch="$2" what="$3"; shift 3
  if "$@" >/dev/null 2>&1; then
    echo "XPASS $id: $what (expected to fail until $branch; that branch removes the mark)"; failures=$((failures + 1))
  else
    echo "xfail $id: $what (until $branch)"
  fi
}
edg13() {
  $COMPOSE exec -T sample-system-eu python -c "
import json, sys, urllib.request
status = json.load(urllib.request.urlopen('http://127.0.0.1:8000/v1/status', timeout=5))
sys.exit(0 if status.get('last_round_ok') is True and status.get('facts_last_round', 0) > 0 else 1)"
}
edg14() {
  local path code
  for path in /v1/risk/factor_exposure_changes /v1/turns /v1/sessions /mcp/risk /api/v1/me /admin/ /realms/master/ /readyz; do
    code="$(status "http://127.0.0.1:8090$path" -X POST --max-time 5)"
    [ "$code" = 404 ] || return 1
  done
}
edg15() {
  local door name
  door="$($COMPOSE ps -q api-door-eu)"
  for name in keycloak portal-eu ask-service-eu query-api-eu platform-db-eu edge; do
    if docker exec "$door" nslookup "$name" >/dev/null 2>&1; then return 1; fi
  done
}
edg16() {
  local out
  out="$(docker run --rm -p 127.0.0.1:8080:8080 --entrypoint true caddy:2.11 2>&1)"
  printf '%s' "$out" | grep -q 8080 || return 1
  grep -rqsi "port is already allocated" "$root"/docs/runbook*.md "$root"/docs/*/runbook*.md
}
xcase EDG-13 "33 feat/systems-door" "the sample system gets a token and calls its two operations through 8090" edg13
xcase EDG-14 "33 feat/systems-door" "through 8090 the agents' query API, ask-service, the portal and Keycloak admin are 404" edg14
xcase EDG-15 "33 feat/systems-door" "from api-door-eu nothing but session-service-eu and systems-query-eu resolves" edg15
xcase EDG-16 "37 feat/proof-clean-run-and-runbook" "a taken host port gives a plain error naming the port, and the runbook says what to do" edg16

echo
if [ "$failures" -eq 0 ]; then echo "front door on the running platform: all ok"; else echo "front door on the running platform: $failures FAIL"; fi
exit $(( failures == 0 ? 0 : 1 ))
