#!/bin/sh
# Route tests of ifp/edge. Runs inside the image (build stage "test").
# The case numbers E1 to E17 are those of docs/contracts/api/edge.md, section 11, and of TESTPLAN.md;
# EDG-nn are the cases of docs/test-plans/front-door.md; W1 is the web-stage drift check.
set -u
. /opt/ifp/tests/lib.sh

HEALTH='{"status":"ok","service":"edge","cell":"global"}'
NOT_FOUND='{"error":{"code":"not_found","message":"There is nothing at this address.","audit_ref":null}}'
NOT_GET='{"error":{"code":"method_not_allowed","message":"This address accepts GET only.","audit_ref":null}}'
TOO_LARGE='{"error":{"code":"payload_too_large","message":"The request is too large.","audit_ref":null}}'
NO_PORTAL='{"error":{"code":"portal_unavailable","message":"The portal is starting or cannot be reached. Try again in a moment.","audit_ref":null}}'
NO_SIGNIN='{"error":{"code":"identity_unavailable","message":"Sign-in is starting or cannot be reached. Try again in a moment.","audit_ref":null}}'

# The Caddyfile must be valid as shipped (with its built-in default addresses). EDG-01.
if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >"$T/validate.log" 2>&1; then
  ok "E0 (EDG-01): the Caddyfile is valid with its default settings"
else
  bad "E0 (EDG-01): the Caddyfile is not valid"; cat "$T/validate.log"
fi

echo "== the image holds the built pages and no Node.js (EDG-17)"
check EDG-17 "the web gate (type check, lint, unit tests, client check) passed before this stage" [ -f /tmp/web-tests-passed ]
check EDG-17 "/srv/web holds index.html" [ -s /srv/web/index.html ]
check EDG-17 "/srv/web holds favicon.svg (portal/web/public)" grep -q '<svg' /srv/web/favicon.svg
check EDG-17 "/srv/web/assets holds a hashed script" sh -c 'ls /srv/web/assets | grep -Eq "^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{8,}\.js$"'
check EDG-17 "/srv/web/assets holds a hashed style sheet" sh -c 'ls /srv/web/assets | grep -Eq "^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{8,}\.css$"'
check EDG-17 "/srv/web/assets holds the bundled Inter font (branch 38)" sh -c 'ls /srv/web/assets | grep -Eq "^inter-[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{8,}\.woff2$"'
extra="$(cd /srv/web && find . -type f | sed 's|^\./||' | grep -Ev '^(index\.html|favicon\.svg|assets/[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{8,}\.(js|css|woff2|woff))$')"
check EDG-17 "/srv/web holds nothing else (no source, no map, no node_modules)${extra:+: $extra}" [ -z "$extra" ]
check EDG-17 "index.html loads its script from /assets/ of this site" grep -q 'src="/assets/[^"]*\.js"' /srv/web/index.html
check EDG-17 "no Node.js in the door" sh -c '! command -v node >/dev/null 2>&1 && ! command -v npm >/dev/null 2>&1'
check EDG-17 "no build folder and no node_modules in the door" sh -c '[ ! -e /web ] && [ -z "$(find / -xdev -name node_modules -maxdepth 4 2>/dev/null)" ]'

echo "== the web stages agree with portal/web/Dockerfile (W1)"
# Prints the instructions of one stage: continuation lines joined, spaces squeezed, comments
# and the FROM line left out.
stage_lines() { # <file> <stage>
  awk -v want="$2" '
    /^FROM / { on = ($NF == want); next }
    !on { next }
    /^[ \t]*#/ || /^[ \t]*$/ { next }
    { line = line " " $0
      if (line ~ /\\[ \t]*$/) { sub(/\\[ \t]*$/, "", line); next }
      gsub(/[ \t]+/, " ", line); sub(/^ /, "", line); print line; line = "" }
  ' "$1"
}
D=/opt/ifp/tests/dockerfiles
stage_lines "$D/web.Dockerfile" deps > "$T/web-deps"
stage_lines "$D/edge.Dockerfile" web-deps > "$T/edge-deps"
check W1 "stage web-deps copies the same files to the same places and installs the same way as stage deps of portal/web ($(wc -l < "$T/edge-deps") lines)" \
  sh -c "[ -s '$T/web-deps' ] && cmp -s '$T/web-deps' '$T/edge-deps'"
stage_lines "$D/web.Dockerfile" test > "$T/web-test"
stage_lines "$D/edge.Dockerfile" web-test | sed 's| && touch /web/.tests-passed$||' > "$T/edge-test"
check W1 "stage web-test runs the commands of stage test of portal/web: $(cat "$T/edge-test")" \
  sh -c "[ -s '$T/web-test' ] && cmp -s '$T/web-test' '$T/edge-test'"
stage_lines "$D/web.Dockerfile" build > "$T/web-build"
stage_lines "$D/edge.Dockerfile" web-build > "$T/edge-build"
check W1 "stage web-build runs the commands of stage build of portal/web: $(cat "$T/edge-build")" \
  sh -c "[ -s '$T/web-build' ] && cmp -s '$T/web-build' '$T/edge-build'"
if ! cmp -s "$T/web-deps" "$T/edge-deps"; then diff "$T/web-deps" "$T/edge-deps"; fi

caddy run --config /opt/ifp/tests/stubs.Caddyfile --adapter caddyfile >"$T/stubs.log" 2>&1 &
STUBS_PID=$!
# EDGE_WEB_DEV is set and empty, as Compose passes it without the profile "dev".
EDGE_PORTAL_EU=127.0.0.1:18001 EDGE_PORTAL_US=127.0.0.1:18002 EDGE_KEYCLOAK=127.0.0.1:18003 EDGE_WEB_DEV= \
  caddy run --config /etc/caddy/Caddyfile --adapter caddyfile >"$T/edge.log" 2>&1 &
EDGE_PID=$!
if ! wait_for 8080 || ! wait_for 18001; then
  bad "the door did not start"; cat "$T/edge.log"; finish "ifp/edge"; exit 1
fi

echo "== what the door must do"
for port in 8080 8081 8082; do
  req "$port" GET /healthz
  check E1 "GET :$port/healthz -> 200 and the JSON of the contract" [ "$STATUS $BODY" = "200 $HEALTH" ]
  check E1 ":$port/healthz is JSON" header_has 'content-type: application/json'
done
if wget -q --spider http://127.0.0.1:8080/healthz; then ok "E1: the health check command itself passes"; else bad "E1: the health check command fails"; fi

expect E2 200 8080 GET /api/v1/me "stub=portal-eu method=GET uri=/api/v1/me "
expect E2 200 8081 GET /api/v1/me "stub=portal-us method=GET uri=/api/v1/me "
expect E2 200 8080 POST /api/v1/questions "stub=portal-eu method=POST uri=/api/v1/questions "
expect E2 200 8080 GET "/api/readyz?x=1" "uri=/api/readyz?x=1 "
expect E2 200 8081 DELETE /api/v1/thing/7 "stub=portal-us method=DELETE"
check E2 "the Host header goes on unchanged, and the door says who asked" \
  has "host=[localhost:8081]"
check E2 "X-Forwarded-Proto and X-Forwarded-Host are written by the door" \
  has "xff=[127.0.0.1] xfproto=[http] xfhost=[localhost:8081]"

for path in /ask /c/cnv_x / /steward/quality; do
  req 8080 GET "$path"
  check E3 "GET :8080$path -> 200, the page" [ "$STATUS" = 200 ]
  check E3 "GET :8080$path is index.html" has '<div id="root">'
  check E3 "GET :8080$path is not cached" header_has 'cache-control: no-cache'
done
req 8081 GET /ask
check E3 "the page carries the content security policy" header_has "content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
check E3 "the page carries nosniff" header_has 'x-content-type-options: nosniff'
check E3 "the page carries X-Frame-Options DENY" header_has 'x-frame-options: DENY'
check E3 "the page carries Referrer-Policy same-origin" header_has 'referrer-policy: same-origin'
req 8080 HEAD /ask
check E3 "HEAD :8080/ask -> 200, not cached" sh -c "[ '$STATUS' = 200 ] && printf '%s' \"\$0\" | grep -qi 'cache-control: no-cache'" "$HEADERS"

# The icon is the file of portal/web/public, not the page (branch 23 left it to this branch).
req 8080 GET /favicon.svg
check E3 "GET :8080/favicon.svg -> 200, the icon itself" sh -c "[ '$STATUS' = 200 ] && printf '%s' \"\$0\" | grep -q '<svg'" "$BODY"
check E3 "the icon is served as image/svg+xml" header_has 'content-type: image/svg+xml'
check E3 "the icon is not cached for good (no-cache)" header_has 'cache-control: no-cache'
check E3 "the icon carries the content security policy" header_has "content-security-policy: default-src 'self'"
if has '<div id="root">'; then bad "E3: /favicon.svg answers the page"; else ok "E3: /favicon.svg does not answer the page"; fi

echo "== only the page and /api/ exist on the portal ports (EDG-08, EDG-10)"
# Paths that would reach a platform service elsewhere: on 8080 they are only the page
# (index.html, where the React router shows "There is no such page"); no service is asked.
for path in /v1/risk/exposures /mcp/tools /readyz /v1/turns /v1/sessions /realms/ifp/x /admin/ /metrics; do
  req 8080 GET "$path"
  check EDG-08 "GET :8080$path -> the page, no service is called" \
    sh -c "[ '$STATUS' = 200 ] && printf '%s' \"\$0\" | grep -q '<div id=\"root\">' && ! printf '%s' \"\$0\" | grep -q 'stub='" "$BODY"
done
req 8080 POST /v1/turns
check EDG-08 "POST :8080/v1/turns -> 405, no service is called" [ "$STATUS $BODY" = "405 $NOT_GET" ]
# Port 8080 is the EU portal whatever the request says about the US portal.
HOST=localhost:8081
req 8080 GET /api/v1/me
check EDG-10 "Host localhost:8081 on port 8080 -> the EU portal" has "stub=portal-eu"
HOST=portal-us:8000
req 8080 GET /api/v1/me
check EDG-10 "Host portal-us:8000 on port 8080 -> the EU portal" has "stub=portal-eu"
HOST=""
req 8080 GET http://portal-us:8000/api/v1/me
check EDG-10 "an absolute address of portal-us on port 8080 -> the EU portal" has "stub=portal-eu"
req 8080 GET /api/../../portal-us/api/v1/me
check EDG-10 "a path with .. on port 8080 never reaches the US portal" hasnt "stub=portal-us"
req 8081 GET /api/v1/me 'X-Forwarded-Host: localhost:8080'
check EDG-10 "the mirror: X-Forwarded-Host localhost:8080 on port 8081 -> the US portal" has "stub=portal-us"

ASSET="$(ls /srv/web/assets | grep '\.js$' | head -n 1)"
STYLE="$(ls /srv/web/assets | grep '\.css$' | head -n 1)"
req 8081 GET "/assets/$STYLE"
check E4 "GET :8081/assets/$STYLE -> 200, a style sheet cached for a year" \
  sh -c "[ '$STATUS' = 200 ] && printf '%s' \"\$0\" | grep -qi 'cache-control: public, max-age=31536000, immutable' && printf '%s' \"\$0\" | grep -qi 'content-type: text/css'" "$HEADERS"
req 8080 GET "/assets/$ASSET"
check E4 "GET :8080/assets/$ASSET -> 200" [ "$STATUS" = 200 ]
check E4 "a script is served as JavaScript" header_has 'content-type: text/javascript'
check E4 "an asset is cached for a year, immutable" header_has 'cache-control: public, max-age=31536000, immutable'
check E4 "an asset carries the security headers too" header_has 'x-content-type-options: nosniff'
FONT="$(ls /srv/web/assets | grep '\.woff2$' | head -n 1)"
req 8080 GET "/assets/$FONT"
check E4 "GET :8080/assets/$FONT -> 200: the bundled font is served by the door (branch 38)" [ "$STATUS" = 200 ]
check E4 "the font is served as a font" header_has 'content-type: font/woff2'
check E4 "the font is cached for a year, immutable" header_has 'cache-control: public, max-age=31536000, immutable'
req 8080 GET "/assets/$ASSET" 'Accept-Encoding: gzip'
check E4 "a static file is compressed when the browser accepts it" header_has 'content-encoding: gzip'
req 8080 GET /api/v1/me 'Accept-Encoding: gzip'
if header_has 'content-encoding'; then bad "E4: an API answer is compressed by the door"; else ok "E4: an API answer is never compressed by the door"; fi

req 8080 GET /assets/missing.js
check E5 "a missing asset -> 404 not_found, not the page" [ "$STATUS $BODY" = "404 $NOT_FOUND" ]
check E5 "the 404 is JSON and is not cached" header_has 'cache-control: no-store'
if header_has 'immutable'; then bad "E5: the 404 carries the cache header of an asset"; else ok "E5: the 404 does not carry the cache header of an asset"; fi

for method in POST PUT DELETE PATCH; do
  req 8080 "$method" /ask
  check E6 "$method :8080/ask -> 405 method_not_allowed" [ "$STATUS $BODY" = "405 $NOT_GET" ]
done
req 8081 POST /
check E6 "POST :8081/ -> 405, as JSON" header_has 'content-type: application/json'

req 8080 GET /api/v1/me 'Authorization: Bearer abc|X-IFP-Assertion: forged|X-IFP-Approval: forged|X-IFP-Request-Id: forged|X-IFP-Remote-Authorization: forged|X-Forwarded-For: 1.2.3.4|X-Forwarded-Proto: https|X-Forwarded-Host: evil.example|X-Forwarded-Port: 443'
check E7 "the request reaches the portal" has "stub=portal-eu"
check E7 "Authorization is removed" has "authorization=[]"
check E7 "X-IFP-Assertion is removed" has "assertion=[]"
check E7 "X-IFP-Approval is removed" has "approval=[]"
check E7 "X-IFP-Request-Id is removed" has "request-id=[]"
check E7 "X-IFP-Remote-Authorization is removed" has "remote=[]"
check E7 "X-Forwarded-For is written again by the door" has "xff=[127.0.0.1]"
check E7 "X-Forwarded-Proto and -Host are written again by the door" has "xfproto=[http] xfhost=[localhost:8080]"
check E7 "any other X-Forwarded header is removed" has "xfport=[]"
check E7 "nothing forged is left" hasnt "forged"

req 8080 GET /api/v1/me 'Cookie: ifp_eu_session=a; ifp_us_session=b; other=c'
check E8 "port 8080: the EU portal gets its own cookie and the others, not the US one" has "cookie=[ifp_eu_session=a; other=c]"
req 8081 GET /api/v1/me 'Cookie: ifp_eu_session=a; ifp_us_session=b; other=c'
check E8 "port 8081: the US portal gets its own cookie and the others, not the EU one" has "cookie=[ifp_us_session=b; other=c]"
req 8080 GET /api/v1/me 'Cookie: ifp_us_session=b; ifp_us_csrf=d; ifp_eu_csrf=e'
check E8 "the other cell's cookies are removed at the start of the header as well" has "cookie=[ifp_eu_csrf=e]"
req 8080 GET /api/v1/me 'Cookie: ifp_us_session=b'
check E8 "a header with only the other cell's cookie is removed" has "cookie=[]"
req 8080 GET /api/v1/me 'Cookie: xifp_us_session=b; myifp_us_=1'
check E8 "a cookie that only contains the prefix is kept" has "cookie=[xifp_us_session=b; myifp_us_=1]"

req 8082 GET /realms/ifp/x 'Cookie: ifp_eu_session=a; KEYCLOAK_IDENTITY=k; ifp_us_csrf=c'
check E9 "Keycloak gets its own cookie only" has "stub=keycloak method=GET uri=/realms/ifp/x host=[localhost:8082] cookie=[KEYCLOAK_IDENTITY=k]"

req 8082 GET /resources/x.css
check E11 "GET :8082/resources/x.css reaches Keycloak with Host localhost:8082" has "stub=keycloak method=GET uri=/resources/x.css host=[localhost:8082]"
check E11 "with X-Forwarded-Proto http and X-Forwarded-Host localhost:8082" has "xfproto=[http] xfhost=[localhost:8082]"
req 8082 POST /realms/ifp/login-actions/authenticate 'Authorization: Basic abc' 'username=x'
check E11 "POST :8082/realms/ifp/login-actions/authenticate reaches Keycloak" has "stub=keycloak method=POST uri=/realms/ifp/login-actions/authenticate host=[localhost:8082]"
check E11 "Keycloak keeps the Authorization header (its clients sign in with it)" has "authorization=[Basic abc]"
expect E11 200 8082 GET /realms/ifp/.well-known/openid-configuration "stub=keycloak"
expect E11 200 8082 GET "/realms/ifp/protocol/openid-connect/auth?client_id=a&state=b" "uri=/realms/ifp/protocol/openid-connect/auth?client_id=a&state=b "

HOST=edge:8080
expect E15 200 8080 GET /api/v1/me "stub=portal-eu method=GET uri=/api/v1/me host=[edge:8080]"
expect E15 200 8080 GET /ask '<div id="root">'
HOST=edge:8082
expect E15 200 8082 GET /realms/ifp/.well-known/openid-configuration "stub=keycloak"
HOST=""

echo "== what the door must refuse"
# The portal ports never reach Keycloak: these paths get the web page.
req 8080 GET /realms/ifp/protocol/openid-connect/auth
if has "stub=keycloak"; then bad "E10: port 8080 reached Keycloak"; else ok "E10: port 8080 does not reach Keycloak"; fi
req 8081 GET /admin/master/console/
if has "stub=keycloak"; then bad "E10: port 8081 reached Keycloak"; else ok "E10: port 8081 does not reach Keycloak"; fi

# The sign-in port forwards the realm's paths only.
for path in / /admin /admin/ /admin/master/console/ /admin/realms/ifp/users \
            /realms/master/protocol/openid-connect/token /realms/master/ /realms/ /realms/ifp \
            /realms/ifpx/account /api/v1/ping /health /health/ready /metrics /resources \
            /realms/ifp/../master/protocol/openid-connect/token \
            /realms/ifp/%2e%2e/master/protocol/openid-connect/token \
            /realms/ifp/..%2f..%2fadmin/master/console/ \
            /resources/../admin/master/console/ \
            /resources/%2E%2E/admin/ \
            /realms/ifp/../../admin/; do
  req 8082 GET "$path"
  check E10 "GET :8082$path -> 404 not_found, Keycloak is not called" [ "$STATUS $BODY" = "404 $NOT_FOUND" ]
done
req 8082 POST /admin/realms
check E10 "POST :8082/admin/realms -> 404 not_found" [ "$STATUS $BODY" = "404 $NOT_FOUND" ]
check E10 "a refusal is JSON" header_has 'content-type: application/json'
req 8082 POST /resources/x.css
check E10 "POST :8082/resources/x.css -> 404 (page resources are read only)" [ "$STATUS $BODY" = "404 $NOT_FOUND" ]

# A body of 2 MiB.
head -c 2097152 /dev/zero | tr '\0' 'a' > "$T/big"
{
  printf 'POST /api/v1/turns HTTP/1.1\r\nHost: localhost:8080\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: 2097152\r\n\r\n'
  cat "$T/big"
  sleep 0.3
} | nc 127.0.0.1 8080 2>/dev/null | tr -d '\r' > "$T/resp.txt"
STATUS="$(head -n 1 "$T/resp.txt" | cut -d' ' -f2)"; BODY="$(sed '1,/^$/d' "$T/resp.txt")"
check E14 "a body of 2 MiB -> 413 payload_too_large" [ "$STATUS $BODY" = "413 $TOO_LARGE" ]
head -c 1048576 /dev/zero | tr '\0' 'a' > "$T/fits"
{
  printf 'POST /api/v1/turns HTTP/1.1\r\nHost: localhost:8080\r\nConnection: close\r\nContent-Length: 1048576\r\n\r\n'
  cat "$T/fits"
  sleep 0.3
} | nc 127.0.0.1 8080 2>/dev/null | tr -d '\r' > "$T/resp.txt"
STATUS="$(head -n 1 "$T/resp.txt" | cut -d' ' -f2)"; BODY="$(sed '1,/^$/d' "$T/resp.txt")"
check E14 "a body of exactly 1 MiB is passed on" has "stub=portal-eu method=POST uri=/api/v1/turns"
check E14 "with its full length" has "length=[1048576]"

echo "== an event stream is not held back"
# A stream that sends one event at 0 s, 1 s and 2 s (through the US stub, path /api/v1/stream).
{
  printf 'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\nConnection: close\r\n\r\n'
  for n in 1 2 3; do printf 'data: event-%s\n\n' "$n"; sleep 1; done
} | nc -l -p 18004 >/dev/null 2>&1 &
sleep 0.1
{ printf 'GET /api/v1/stream HTTP/1.1\r\nHost: localhost:8081\r\nAccept: text/event-stream\r\nConnection: close\r\n\r\n'; sleep 4; } \
  | nc 127.0.0.1 8081 > "$T/stream" 2>/dev/null &
STREAM_PID=$!
sleep 0.5
if grep -q 'event-1' "$T/stream" && ! grep -q 'event-2' "$T/stream"; then
  ok "E13: the first event is there before the second is sent"
else bad "E13: after 0.6 s the stream holds: $(tr -d '\r' < "$T/stream" | tr '\n' ' ')"; fi
sleep 1
if grep -q 'event-2' "$T/stream" && ! grep -q 'event-3' "$T/stream"; then
  ok "E13: the second event is there before the third is sent"
else bad "E13: after 1.6 s the stream holds: $(tr -d '\r' < "$T/stream" | tr '\n' ' ')"; fi
wait "$STREAM_PID" 2>/dev/null
if grep -q 'event-3' "$T/stream"; then ok "E13: the stream ends with the third event"; else bad "E13: the third event never came"; fi
if grep -qi 'content-encoding' "$T/stream"; then bad "E13: the stream is compressed"; else ok "E13: the stream is not compressed"; fi

echo "== the access log"
req 8080 GET "/api/v1/me?code=abc-one-time&state=xyz" 'Cookie: ifp_eu_session=secret-cookie-value|Authorization: Bearer secret-token-value'
req 8082 GET "/realms/ifp/protocol/openid-connect/auth?code=abc-one-time" 'Cookie: KEYCLOAK_IDENTITY=secret-cookie-value'
sleep 0.3
check E16 "the access log has a line for the request" grep -q '"uri":"/api/v1/me"' "$T/edge.log"
check E16 "the line has method, status, duration and size" grep -q '"method":"GET".*"duration":.*"size":.*"status":200' "$T/edge.log"
check E16 "the line names the port (in the host)" grep -q '"host":"localhost:8080"' "$T/edge.log"
for secret in abc-one-time xyz secret-cookie-value secret-token-value; do
  if grep -q -- "$secret" "$T/edge.log"; then bad "E16: the log holds '$secret'"; else ok "E16: the log does not hold '$secret'"; fi
done
if grep -qi 'cookie\|authorization' "$T/edge.log"; then bad "E16: the log holds a header name: $(grep -i 'cookie\|authorization' "$T/edge.log" | head -n 1 | head -c 300)"; else ok "E16: the log holds no Cookie, Set-Cookie or Authorization header"; fi
if grep -q '"uri":"/healthz"' "$T/edge.log"; then bad "E16: health checks fill the log"; else ok "E16: health checks are not logged"; fi

echo "== when the services behind the door are down"
kill "$STUBS_PID"; wait "$STUBS_PID" 2>/dev/null
req 8080 GET /api/v1/ping
check E12 "GET :8080/api/v1/ping -> 502 portal_unavailable" [ "$STATUS $BODY" = "502 $NO_PORTAL" ]
req 8081 GET /api/readyz
check E12 "GET :8081/api/readyz -> 502 portal_unavailable" [ "$STATUS $BODY" = "502 $NO_PORTAL" ]
req 8082 GET /realms/ifp/protocol/openid-connect/auth
check E12 "GET :8082/realms/ifp/... -> 502 identity_unavailable" [ "$STATUS $BODY" = "502 $NO_SIGNIN" ]
check E12 "the 502 is JSON" header_has 'content-type: application/json'
req 8080 GET /healthz
check E12 "the door itself stays healthy" [ "$STATUS $BODY" = "200 $HEALTH" ]
if wget -q --spider http://127.0.0.1:8080/healthz; then ok "EDG-18: the health check passes while no service behind the door is up (edge.md 9: it waits for nothing)"; else bad "EDG-18: the health check fails while the services are down"; fi
expect E12 200 8080 GET / '<div id="root">'
expect E12 200 8081 GET /ask '<div id="root">'

kill "$EDGE_PID"; wait "$EDGE_PID" 2>/dev/null
if wget -q -T 2 --spider http://127.0.0.1:8080/healthz 2>/dev/null; then bad "EDG-18: the health check passes with the door stopped"; else ok "EDG-18: the health check fails when the door does not answer"; fi

echo "== profile dev: pages from the development server"
# The US stub on 18002 stands in for the development server.
caddy run --config /opt/ifp/tests/stubs.Caddyfile --adapter caddyfile >"$T/stubs.log" 2>&1 &
STUBS_PID=$!
EDGE_PORTAL_EU=127.0.0.1:18001 EDGE_PORTAL_US=127.0.0.1:18002 EDGE_KEYCLOAK=127.0.0.1:18003 EDGE_WEB_DEV=127.0.0.1:18003 \
  caddy run --config /etc/caddy/Caddyfile --adapter caddyfile >"$T/edge-dev.log" 2>&1 &
EDGE_PID=$!
if wait_for 8080 && wait_for 18001; then
  expect E17 200 8080 GET /ask "stub=keycloak method=GET uri=/ask "
  expect E17 200 8081 GET /src/main.tsx "stub=keycloak method=GET uri=/src/main.tsx "
  expect E17 200 8080 GET /api/v1/me "stub=portal-eu method=GET uri=/api/v1/me "
  expect E17 404 8082 GET /admin/ '"code":"not_found"'
else
  bad "E17: the door did not start with EDGE_WEB_DEV set"; cat "$T/edge-dev.log"
fi
kill "$EDGE_PID" "$STUBS_PID"; wait "$EDGE_PID" "$STUBS_PID" 2>/dev/null

finish "ifp/edge"
