#!/bin/sh
# Route tests of ifp/api-door. Runs inside the image (build stage "test").
# Case numbers: D1, D4, D8 and D9 are those of docs/contracts/api/api-door.md, section 8;
# the others are listed in TESTPLAN.md.
set -u
. /opt/ifp/tests/lib.sh

P=8090
export DOOR_PORT=$P DOOR_KEYCLOAK=127.0.0.1:18003 DOOR_SESSION=127.0.0.1:18004 DOOR_QUERY=127.0.0.1:18005

if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >"$T/validate.log" 2>&1; then
  ok "1: the Caddyfile is valid"
else
  bad "1: the Caddyfile is not valid"; cat "$T/validate.log"
fi
for name in DOOR_PORT DOOR_KEYCLOAK DOOR_SESSION DOOR_QUERY; do
  ( unset $name; timeout 5 door-start.sh ) >"$T/start.log" 2>&1
  if [ $? -eq 64 ] && grep -q "$name is not set" "$T/start.log"; then ok "2: without $name the door refuses to start and says why"
  else bad "2: without $name the door started"; fi
done
( DOOR_PORT=80 timeout 5 door-start.sh ) >/dev/null 2>&1
if [ $? -eq 64 ]; then ok "2: a port below 1024 is refused"; else bad "2: a port below 1024 was accepted"; fi
( DOOR_PORT=abc timeout 5 door-start.sh ) >/dev/null 2>&1
if [ $? -eq 64 ]; then ok "2: a port that is not a number is refused"; else bad "2: a port that is not a number was accepted"; fi

caddy run --config /opt/ifp/tests/stubs.Caddyfile --adapter caddyfile >"$T/stubs.log" 2>&1 &
STUBS_PID=$!
door-start.sh >"$T/door.log" 2>&1 &
DOOR_PID=$!
if ! wait_for $P || ! wait_for 18003; then
  bad "the door did not start"; cat "$T/door.log"; finish "ifp/api-door"; exit 1
fi

echo "== what the door must do"
req $P GET /healthz
check D1 "GET /healthz -> 200, body ok" [ "$STATUS $BODY" = "200 ok" ]
check D1 "/healthz is text/plain" header_has 'content-type: text/plain'
if wget -q --spider http://127.0.0.1:$P/healthz; then ok "D1: the health check command itself passes"; else bad "D1: the health check command fails"; fi

expect R2 200 $P POST /realms/ifp/protocol/openid-connect/token "stub=keycloak method=POST uri=/realms/ifp/protocol/openid-connect/token "
expect R3 200 $P POST /session/v1/system-sessions "stub=session-service method=POST uri=/v1/system-sessions "
expect R4 200 $P POST /v1/sys-sample-dashboard/funds_by_domicile "stub=systems-query method=POST uri=/v1/sys-sample-dashboard/funds_by_domicile "
expect R4 200 $P GET /v1/keys/envelope "stub=systems-query method=GET uri=/v1/keys/envelope "
expect R4 200 $P GET "/v1/things?limit=5" "stub=systems-query method=GET uri=/v1/things?limit=5 "
expect R5 200 $P POST /mcp/sys-sample-dashboard "stub=systems-query method=POST uri=/mcp/sys-sample-dashboard "
expect R5 200 $P GET /mcp/sys-sample-dashboard "stub=systems-query method=GET uri=/mcp/sys-sample-dashboard "
expect R6 200 $P GET /.well-known/oauth-protected-resource/mcp/sys-sample-dashboard "stub=systems-query method=GET uri=/.well-known/oauth-protected-resource/mcp/sys-sample-dashboard "
expect R7 200 $P GET /openapi/sys-sample-dashboard.json "stub=systems-query method=GET uri=/openapi/sys-sample-dashboard.json "

req $P POST /v1/sys-sample-dashboard/funds_by_domicile 'Authorization: Bearer token-1|X-IFP-Assertion: assertion-1|X-IFP-Request-Id: req_1|Content-Type: application/json|Accept: application/json|Mcp-Session-Id: mcp-1|MCP-Protocol-Version: 2025-06-18|Last-Event-ID: 7|X-IFP-Approval: forged|X-IFP-Remote-Authorization: forged|Cookie: forged=1|Forwarded: for=forged|X-Forwarded-For: 1.2.3.4|X-Forwarded-Proto: https|X-Forwarded-Port: 443' '{}'
check H1 "Authorization, the assertion and the request id go on unchanged" has "authorization=[Bearer token-1] assertion=[assertion-1] request-id=[req_1]"
check H1 "Content-Type and Accept go on unchanged" has "content-type=[application/json] accept=[application/json]"
check H1 "the MCP headers and Last-Event-ID go on unchanged" has "mcp-session=[mcp-1] mcp-version=[2025-06-18] last-event=[7]"
check H2 "X-IFP-Approval and X-IFP-Remote-Authorization are removed" has "approval=[] remote=[]"
check H2 "Cookie and Forwarded are removed" has "cookie=[] forwarded=[]"
check H2 "X-Forwarded-For and -Proto are written by the door, any other is removed" has "xff=[127.0.0.1] xfproto=[http] xfport=[]"
check H2 "nothing forged is left" hasnt "forged"
req $P POST /realms/ifp/protocol/openid-connect/token 'Authorization: Basic abc|Cookie: KEYCLOAK_IDENTITY=k' 'grant_type=client_credentials'
check H2 "the token call keeps Authorization and loses the cookie" has "authorization=[Basic abc]"
check H2 "the token call loses the cookie" has "cookie=[]"

req $P POST /v1/refused
check H3 "an answer of a service goes back unchanged, error body included" [ "$STATUS $BODY" = '403 {"error":{"code":"forbidden","message":"Not allowed.","audit_ref":"aud_1"}}' ]
req $P GET /v1/keys/envelope 'Origin: http://localhost:3000'
if header_has 'access-control-'; then bad "H4: the door sends CORS headers"; else ok "H4: no CORS headers"; fi

echo "== what the door must refuse"
for method in GET PUT DELETE PATCH; do
  req $P $method /realms/ifp/protocol/openid-connect/token
  check D9 "$method on the token path -> 405, empty body" [ "$STATUS|$BODY" = "405|" ]
  req $P $method /session/v1/system-sessions
  check D9 "$method on the system-session path -> 405, empty body" [ "$STATUS|$BODY" = "405|" ]
done
req $P GET /session/v1/system-sessions
check D9 "a 405 names the allowed method" header_has 'allow: POST'
for method in POST PUT DELETE; do
  req $P $method /.well-known/oauth-protected-resource/mcp/sys-sample-dashboard
  check D9 "$method on the metadata path -> 405, empty body" [ "$STATUS|$BODY" = "405|" ]
  req $P $method /openapi/sys-sample-dashboard.json
  check D9 "$method on an OpenAPI document -> 405, empty body" [ "$STATUS|$BODY" = "405|" ]
done

for path in / /readyz /admin/ /admin/master/console/ \
            /realms/ifp/protocol/openid-connect/auth \
            /realms/ifp/protocol/openid-connect/certs \
            /realms/ifp/protocol/openid-connect/token/introspect \
            /realms/ifp/.well-known/openid-configuration \
            /realms/ifp/account /realms/master/ \
            /realms/master/protocol/openid-connect/token \
            /realms/ifp/protocol/openid-connect/token/ \
            /session /session/ /session/healthz /session/readyz \
            /session/v1/sessions /session/v1/keys /session/v1/steward-sessions \
            /session/v1/system-sessions/ses_1 /session/v1/approvals \
            /session/v2/system-sessions \
            /v1 /v2/things /mcp /openapi /api/v1/ping /resources/x.css \
            /.well-known/openid-configuration /.well-known/oauth-protected-resource \
            /v1/../session/v1/sessions \
            /v1/%2e%2e/readyz \
            /v1/..%2fadmin/ \
            /session/v1/system-sessions/../sessions \
            /mcp/../realms/master/protocol/openid-connect/token; do
  for method in GET POST; do
    req $P $method "$path"
    check D4 "$method $path -> 404, empty body, no service is called" [ "$STATUS|$BODY" = "404|" ]
  done
done

# A body of 2 MiB is refused before it reaches a service; 1 MiB passes.
head -c 2097152 /dev/zero | tr '\0' 'a' > "$T/big"
{
  printf 'POST /v1/big HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nContent-Length: 2097152\r\n\r\n'
  cat "$T/big"
  sleep 0.3
} | nc 127.0.0.1 $P 2>/dev/null | tr -d '\r' > "$T/resp.txt"
STATUS="$(head -n 1 "$T/resp.txt" | cut -d' ' -f2)"; BODY="$(sed '1,/^$/d' "$T/resp.txt")"
check D8 "a body of 2 MiB -> 413, empty body" [ "$STATUS|$BODY" = "413|" ]
head -c 1048576 /dev/zero | tr '\0' 'a' > "$T/fits"
{
  printf 'POST /v1/fits HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nContent-Length: 1048576\r\n\r\n'
  cat "$T/fits"
  sleep 0.3
} | nc 127.0.0.1 $P 2>/dev/null | tr -d '\r' > "$T/resp.txt"
STATUS="$(head -n 1 "$T/resp.txt" | cut -d' ' -f2)"; BODY="$(sed '1,/^$/d' "$T/resp.txt")"
check D8 "a body of exactly 1 MiB is passed on" has "stub=systems-query method=POST uri=/v1/fits "

echo "== an event stream of the MCP surface is not held back"
{
  printf 'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n'
  for n in 1 2 3; do printf 'data: event-%s\n\n' "$n"; sleep 1; done
} | nc -l -p 18006 >/dev/null 2>&1 &
sleep 0.1
{ printf 'GET /mcp/stream HTTP/1.1\r\nHost: localhost\r\nAccept: text/event-stream\r\nConnection: close\r\n\r\n'; sleep 4; } \
  | nc 127.0.0.1 $P > "$T/stream" 2>/dev/null &
STREAM_PID=$!
sleep 0.5
if grep -q 'event-1' "$T/stream" && ! grep -q 'event-2' "$T/stream"; then
  ok "S1: the first event is there before the second is sent"
else bad "S1: after 0.6 s the stream holds: $(tr -d '\r' < "$T/stream" | tr '\n' ' ')"; fi
sleep 1
if grep -q 'event-2' "$T/stream" && ! grep -q 'event-3' "$T/stream"; then
  ok "S1: the second event is there before the third is sent"
else bad "S1: after 1.6 s the stream holds: $(tr -d '\r' < "$T/stream" | tr '\n' ' ')"; fi
wait "$STREAM_PID" 2>/dev/null

echo "== the access log"
req $P POST "/v1/sys-sample-dashboard/funds_by_domicile?secret-query=1" 'Authorization: Bearer secret-token-value|X-IFP-Assertion: secret-assertion-value|X-IFP-Request-Id: req_logged_1'
sleep 0.3
check L1 "the access log has a line for the request, without its query string" grep -q '"uri":"/v1/sys-sample-dashboard/funds_by_domicile"' "$T/door.log"
check L1 "the line has method, status and duration" grep -q '"method":"POST".*"duration":.*"status":200' "$T/door.log"
check L1 "the line has the request id" grep -q '"request_id":"req_logged_1"' "$T/door.log"
for secret in secret-query secret-token-value secret-assertion-value; do
  if grep -q -- "$secret" "$T/door.log"; then bad "L1: the log holds '$secret'"; else ok "L1: the log does not hold '$secret'"; fi
done
if grep -q '"uri":"/healthz"' "$T/door.log"; then bad "L1: health checks fill the log"; else ok "L1: health checks are not logged"; fi

echo "== when the services behind the door are down"
kill "$STUBS_PID"; wait "$STUBS_PID" 2>/dev/null
for call in "POST /realms/ifp/protocol/openid-connect/token" "POST /session/v1/system-sessions" "GET /v1/things" "GET /mcp/x" "GET /openapi/x.json"; do
  req $P ${call% *} "${call#* }"
  check F1 "$call -> 502, empty body" [ "$STATUS|$BODY" = "502|" ]
done
req $P GET /healthz
check F1 "the door itself stays healthy" [ "$STATUS $BODY" = "200 ok" ]

kill "$DOOR_PID"; wait "$DOOR_PID" 2>/dev/null

# The same file serves the US cell on its own port.
DOOR_PORT=8091 door-start.sh >"$T/door-us.log" 2>&1 &
DOOR_PID=$!
if wait_for 8091; then ok "14: with DOOR_PORT=8091 the door listens on 8091"; else bad "14: the door did not listen on 8091"; fi
req 8090 GET /healthz
if [ -z "$STATUS" ]; then ok "14: and not on 8090"; else bad "14: still answering on 8090"; fi
kill "$DOOR_PID"; wait "$DOOR_PID" 2>/dev/null

finish "ifp/api-door"
