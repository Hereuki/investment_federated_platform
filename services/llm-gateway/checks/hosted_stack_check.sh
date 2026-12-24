#!/usr/bin/env bash
# The L4 cases of branch 29 (the hosted route, llm-egress, fake-anthropic) on a RUNNING platform,
# cell EU only. Start the stack with profile test and the FAKE key (never a real one):
#
#   ANTHROPIC_API_KEY=fake-key IFP_HOSTED_BASE_URL=http://fake-anthropic:8000 \
#   IFP_EGRESS_ALLOW=fake-anthropic:8000 IFP_LOCAL_ROUTE=stub \
#     docker compose -p ifp-main --profile test up --build -d
#   COMPOSE="docker compose -p ifp-main" sh services/llm-gateway/checks/hosted_stack_check.sh
#
# The same script on a stack started WITHOUT a key (ANTHROPIC_API_KEY unset; profile test or not)
# runs LLM-16 only: the hosted route "not configured", nothing reaches the proxy or the fake.
# LONG=1 also runs LLM-26 (the fake never answers: about 2 minutes, HOSTED_TIMEOUT_SECONDS 120).
#
# It refuses to run when the gateway holds a key other than "fake-key" (a real key must never be
# sent to the fake, and this check must never call the vendor).
#
# Steps (one line "ok", "xfail" or "FAIL" per check; exit code 0 only when no line says FAIL):
#   0  the settings: LOCAL_ROUTE=stub, the fake's address, EGRESS_ALLOW, the fake running
#   1  where a call may go: llm-egress refuses another host (LLM-30); the gateway has no direct
#      way out (api/llm-egress.md test 11); a container off llm-out cannot reach the proxy
#      (test 12); from local-llm's network only the gateway answers (LLM-31)
#   2  turns through ask-service as the person who owns the context, routes shown local+hosted:
#      LLM-20, 21, 23, 24, 25, 27 (and 26 with LONG=1) on the hosted route (research eu-public);
#      ARS-13, ACL-09, ATR-12, ARK-11, AOP-10 (EU part) and LLM-28 (EU): walled or resident,
#      local only, the fake receives nothing. The US halves (ARS-12, AOP-10 US, LLM-28 US) are
#      xfail: EU-only scope
#   3  LLM-33 and contract case 23: no question marker in the logs of the gateway, the proxy and
#      the agents; the key "fake-key" in no log line
#   4  the memory of llm-egress (64 MiB; the stub peaked at 38) and fake-anthropic (96 MiB)
#   5  audit-service-eu: python -m app.cli verify
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
count_fail() { failures=$((failures + $(grep -c '^FAIL' "$1"))); }

# One script for every container: stack_check.py's helpers (without its main block), then ours.
{ sed '/^if __name__ == "__main__":/,$d' "$root/agents/_runtime/checks/teams/stack_check.py"; cat "$here/hosted_stack_check.py"; } > "$TMP/check.py"
MARK="HSC-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"

in_service() {   # in_service <service> <phase> [-e VAR=value ...]
  local service="$1" phase="$2"; shift 2
  $COMPOSE exec -T -e "CHECK_MARK=$MARK" "$@" "$service" python - "$phase" < "$TMP/check.py" | tr -d '\r'
}

step "0 the settings"
route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
base="$($COMPOSE exec -T llm-gateway-eu printenv HOSTED_BASE_URL 2>/dev/null | tr -d '\r')"
key="$($COMPOSE exec -T llm-gateway-eu printenv ANTHROPIC_API_KEY 2>/dev/null | tr -d '\r')"
allow="$($COMPOSE exec -T llm-egress-eu printenv EGRESS_ALLOW 2>/dev/null | tr -d '\r')"
fake_id="$($COMPOSE ps -q fake-anthropic-eu 2>/dev/null | head -n 1)"
if [ -n "$key" ] && [ "$key" != "fake-key" ]; then
  echo "FAIL  llm-gateway-eu holds an API key that is not 'fake-key'. This check never runs with a real key: start the stack with ANTHROPIC_API_KEY=fake-key (or none)."
  exit 1
fi
key_state="none"; [ "$key" = "fake-key" ] && key_state="fake-key"
unset key
check "llm-gateway-eu runs the stub model (LOCAL_ROUTE=$route; the llama route is branch 28)" test "$route" = "stub"
echo "      key: $key_state; HOSTED_BASE_URL=$base; EGRESS_ALLOW=$allow; fake-anthropic-eu: ${fake_id:+running}${fake_id:-not started (profile test)}"

if [ "$key_state" = "none" ]; then
  step "LLM-16: no key"
  if [ -n "$fake_id" ]; then in_service fake-anthropic-eu clear >/dev/null; fi
  before="$($COMPOSE logs --no-log-prefix llm-egress-eu 2>/dev/null | grep -c '"egress.connection"')"
  for shown in local hosted; do
    result="$(in_service portal-eu turn -e CASE=LLM-16 -e "SHOWN=$shown" | grep '^RESULT ' | cut -c8-)"
    summary="[]"
    [ -n "$fake_id" ] && summary="$(in_service fake-anthropic-eu summary | grep '^SUMMARY ' | cut -c9-)"
    in_service portal-eu judge -e NOKEY=1 -e CASE=LLM-16 -e "SHOWN=$shown" -e "RESULT=$result" -e "SUMMARY=$summary" | tee -a "$TMP/nokey"
  done
  count_fail "$TMP/nokey"
  after="$($COMPOSE logs --no-log-prefix llm-egress-eu 2>/dev/null | grep -c '"egress.connection"')"
  check "LLM-16: llm-egress opened no connection ($before before, $after after)" test "$before" = "$after"
  banner="$(docker logs "$($COMPOSE ps -a -q welcome)" 2>/dev/null | tr -d '\r' | grep -i 'hosted model')"
  check "LLM-16: the welcome banner says '$(echo $banner)'" sh -c "printf '%s' \"\$1\" | grep -q 'not configured'" _ "$banner"
  echo
  if [ "$failures" -eq 0 ]; then echo "hosted stack check (no key): all checks ok"; exit 0; fi
  echo "hosted stack check (no key): $failures check(s) FAIL"; exit 1
fi

check "the hosted route points at the fake (HOSTED_BASE_URL=$base)" test "$base" = "http://fake-anthropic:8000"
check "llm-egress allows the fake only (EGRESS_ALLOW=$allow)" test "$allow" = "fake-anthropic:8000"
check "fake-anthropic-eu runs (profile test)" test -n "$fake_id"
[ -n "$fake_id" ] || { echo "start the stack with --profile test"; exit 1; }

step "1 where a call may go"
out="$($COMPOSE exec -T llm-gateway-eu python -c "
import httpx
c = httpx.Client(proxy='http://llm-egress-eu:8000', trust_env=False, timeout=10)
print(c.get('http://example.org/').status_code, c.get('http://fake-anthropic:8000/healthz').status_code, end=' ')
try:
    c.get('https://example.org/'); print('tunnel', end=' ')
except httpx.ProxyError:
    print('connect-refused', end=' ')
try:
    c.get('https://api.anthropic.com/'); print('vendor-tunnel')
except httpx.ProxyError:
    print('vendor-refused')
" 2>&1 | tr -d '\r')"
check "LLM-30: through llm-egress another host is 403, a tunnel to it refused, even the vendor's host is refused under profile test, the fake 200 ($out)" \
  test "$out" = "403 200 connect-refused vendor-refused"
out="$($COMPOSE exec -T llm-gateway-eu python -c "
import httpx
for url in ('http://fake-anthropic:8000/healthz', 'http://example.org/'):
    try:
        httpx.get(url, timeout=5, trust_env=False); print('reached', end=' ')
    except httpx.HTTPError as exc:
        print('refused', end=' ')
" 2>&1 | tr -d '\r')"
check "egress test 11: the gateway has no direct way to the fake or out ($out)" test "$out" = "refused refused "
out="$($COMPOSE exec -T ask-service-eu python -c "
import httpx
try:
    httpx.get('http://llm-egress-eu:8000/healthz', timeout=5, trust_env=False); print('reached')
except httpx.HTTPError:
    print('refused')
" 2>&1 | tr -d '\r')"
check "egress test 12: ask-service-eu (not on llm-out) cannot reach llm-egress ($out)" test "$out" = "refused"
gateway_id="$($COMPOSE ps -q llm-gateway-eu | head -n 1)"
net="$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$gateway_id" | grep 'eu-llm-local$' | head -n 1)"
if [ -n "$net" ]; then
  # A throw-away probe on local-llm's network (the llama.cpp image has no Python): read-only,
  # uid 10001, no capability, removed at once. It changes nothing in the stack.
  out="$(docker run --rm --network "$net" --read-only --user 10001:10001 --cap-drop ALL --memory 64m \
    --entrypoint python ifp/python-base -c "
import httpx
for url in ('http://llm-gateway-eu:8000/healthz', 'http://llm-egress-eu:8000/healthz', 'http://fake-anthropic:8000/healthz',
            'http://audit-service-eu:8000/healthz', 'http://query-api-eu:8000/healthz', 'http://example.org/'):
    try:
        print(httpx.get(url, timeout=5, trust_env=False).status_code, end=' ')
    except httpx.HTTPError:
        print('x', end=' ')
" 2>&1 | tr -d '\r')"
  check "LLM-31: from local-llm's network only the gateway answers (gateway, egress, fake, audit, query-api, outside: $out)" \
    test "$out" = "200 x x x x x "
else
  bad "LLM-31: the network eu-llm-local of llm-gateway-eu was not found"
fi

step "2 turns through ask-service, routes shown: local and hosted"
CASES="LLM-20 LLM-21 LLM-23 LLM-24 LLM-25 LLM-27 ARS-13 ACL-09 ATR-12 ARK-11 AOP-10"
[ "${LONG:-0}" = "1" ] && CASES="$CASES LLM-26"
for case in $CASES; do
  in_service fake-anthropic-eu clear >/dev/null
  result="$(in_service portal-eu turn -e "CASE=$case" | grep '^RESULT ' | cut -c8-)"
  summary="$(in_service fake-anthropic-eu summary | grep '^SUMMARY ' | cut -c9-)"
  if [ -z "$result" ]; then bad "$case: the turn gave no result"; continue; fi
  in_service portal-eu judge -e "CASE=$case" -e "RESULT=$result" -e "SUMMARY=${summary:-[]}" | tee "$TMP/judge-$case"
  count_fail "$TMP/judge-$case"
done
[ "${LONG:-0}" = "1" ] || echo "skip  LLM-26 (the fake never answers): LONG=1 runs it here; L1 runs it with HOSTED_TIMEOUT_SECONDS=1"
lines="$($COMPOSE logs --no-log-prefix llm-egress-eu 2>/dev/null | grep '"egress.connection"')"
check "LLM-20: llm-egress logged forwarded connections to fake-anthropic:8000, allowed, with no path" \
  sh -c "printf '%s' \"\$1\" | grep '\"kind\": \"forward\"' | grep '\"host\": \"fake-anthropic\"' | grep -q '\"allowed\": true' && ! printf '%s' \"\$1\" | grep -q '/v1/messages'" _ "$lines"
glogs="$($COMPOSE logs --no-log-prefix llm-gateway-eu 2>/dev/null | grep '"hosted_call_failed"')"
check "LLM-25: the gateway read the fake's 529 as hosted_model_overloaded (its log: code and vendor status only)" \
  sh -c "printf '%s' \"\$1\" | grep '\"hosted_model_overloaded\"' | grep -q '\"vendor_status\": 529'" _ "$glogs"
check "LLM-27: the gateway read the cut stream as hosted_model_overloaded" \
  sh -c "printf '%s' \"\$1\" | grep '\"hosted_model_overloaded\"' | grep -q 'stream_cut'" _ "$glogs"
echo "xfail ARS-12, AOP-10 (US cell), LLM-28 (US walled synthetic question): the US cell is out of the EU-only scope (docs/design/left-out.md)"

step "3 logs"
# The logs go to files and are searched there: passed as an argument (as before branch 37) the
# text of a platform that has run for hours is too long for one command line and the check hung.
$COMPOSE logs --no-log-prefix llm-gateway-eu llm-egress-eu agent-research-public-eu agent-research-rl01-eu \
  agent-client-m001-eu agent-trading-m001-eu agent-risk-m001-eu agent-ops-public-eu > "$TMP/logs" 2>/dev/null
check "LLM-33: the question marker $MARK is in no log line of the gateway, the proxy or the agents ($(wc -l < "$TMP/logs" | tr -d ' ') lines)" \
  sh -c "! grep -q \"\$1\" '$TMP/logs'" _ "$MARK"
$COMPOSE logs --no-log-prefix fake-anthropic-eu ask-service-eu audit-service-eu > "$TMP/more" 2>/dev/null
check "case 23: the key 'fake-key' is in no log line (gateway, proxy, fake, agents, ask-service, audit-service; $(cat "$TMP/logs" "$TMP/more" | wc -l | tr -d ' ') lines)" \
  sh -c "! grep -q 'fake-key' '$TMP/logs' '$TMP/more'"

step "4 memory"
for pair in "llm-egress-eu 67108864" "fake-anthropic-eu 100663296" "llm-gateway-eu 268435456"; do
  set -- $pair
  id="$($COMPOSE ps -q "$1" | head -n 1)"
  peak="$($COMPOSE exec -T "$1" cat /sys/fs/cgroup/memory.peak 2>/dev/null | tr -d '\r')"
  events="$($COMPOSE exec -T "$1" cat /sys/fs/cgroup/memory.events 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
  oom_kills="$(printf '%s' "$events" | sed -n 's/.*oom_kill \([0-9]*\).*/\1/p')"
  check "$1: memory peak $(( ${peak:-0} / 1048576 )) MiB of $(( $2 / 1048576 )) (page cache included); oom_kill ${oom_kills:-?}; OOM-killed, restarts: $(docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' "$id")" \
    test "${peak:-0}" -gt 0 -a "${peak:-0}" -lt "$2" -a "${oom_kills:-1}" = 0
done

step "5 the audit trail"
verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')"
echo "      | $(printf '%s' "$verify" | head -c 300)"
check "audit-service-eu: the trail verifies" sh -c "printf '%s' \"\$1\" | grep -qi 'intact'" _ "$verify"

echo
if [ "$failures" -eq 0 ]; then echo "hosted stack check (branch 29): all checks ok"; exit 0; fi
echo "hosted stack check (branch 29): $failures check(s) FAIL"
exit 1
