#!/usr/bin/env bash
# The agents' answer cases with the REAL local model (branch 37): ACL-11, ARS-11, ARS-14, ARK-09's
# answer half and ARK-14, cell EU, on a RUNNING platform started with the default route:
#
#   docker compose up --build -d                                   (IFP_LOCAL_ROUTE unset: llama)
#   sh agents/_runtime/checks/teams/answers_check.sh
#   COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/teams/answers_check.sh
#   SKIP_ARK14=1 ...     leave out ARK-14 (it stops projection-builder-eu for a minute)
#
# The turns are made in portal-eu as the portal makes them (checks/answers_check.py after
# services/ask-service/checks/slice_check.py). clara.client, rita.research, rob.risk, olga.ops and
# tom.trader sign in. AOP-11, ATR-09 and ATR-10 (routing and contexts, left to branch 36 and not
# built there) run first and need no model.
#
# ARK-14 needs the Risk view of M-EU-001 older than the contract allows (max_build_age_hours 168,
# seven days). Nobody can wait seven days in a check, so the check does what seven days without a
# refresh would leave behind:
#   1  it stops the refresh: projection-builder-eu is stopped (no standing build is rebuilt);
#   2  as the database's superuser, inside platform-db-eu, it moves published_at of that one live
#      build back by 8 days, with the guard trigger of reg.build disabled for that one statement
#      (the guard keeps a published build's row unchanged; that is what makes this a test step and
#      never an operation);
#   3  it asks the slice question: refused build_too_stale (ask-service, step 4 of the turn);
#   4  it writes published_at back to its value, enables the guard again, starts
#      projection-builder-eu with docker start, and asks once more: answered.
# The audit trail is not touched (the registry is bookkeeping, not the record); audit verify runs
# last.
#
# One line "ok", "rec" or "FAIL" per check; exit code 0 only when no line says FAIL.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
step() { echo; echo "== $*"; }
collect() { failures=$((failures + $(grep -c '^FAIL' "$1"))); }

{ sed '/^if __name__ == "__main__":/,$d' "$root/services/ask-service/checks/slice_check.py"
  cat "$here/answers_check.py"; } > "$TMP/answers.py"
person() { $COMPOSE exec -T -e "SLICE_USER=$1" portal-eu python - signin < "$root/services/ask-service/checks/slice_check.py" | tr -d '\r'; }
phase() { $COMPOSE exec -T -e "PERSON_TOKEN=$1" portal-eu python - "$2" < "$TMP/answers.py" | tr -d '\r'; }
# A person's access token lives 300 s (the realm's accessTokenLifespan). Since branch 56b a turn may take
# minutes (the fallback of a guided run on the CPU model), so each case signs its person in again first.
fresh() { person "$1"; }

route="$($COMPOSE exec -T llm-gateway-eu printenv LOCAL_ROUTE 2>/dev/null | tr -d '\r')"
CLARA="$(person clara.client)" || { echo "FAIL  clara.client could not sign in: $CLARA"; exit 1; }
RITA="$(person rita.research)" || { echo "FAIL  rita.research could not sign in: $RITA"; exit 1; }
ROB="$(person rob.risk)" || { echo "FAIL  rob.risk could not sign in: $ROB"; exit 1; }
OLGA="$(person olga.ops)" || { echo "FAIL  olga.ops could not sign in: $OLGA"; exit 1; }
TOM="$(person tom.trader)" || { echo "FAIL  tom.trader could not sign in: $TOM"; exit 1; }
ok "clara.client, rita.research, rob.risk, olga.ops and tom.trader signed in through ifp-portal-eu"

step "AOP-11, ATR-09, ATR-10 routing and contexts (either route)"
phase "$(fresh olga.ops)" aop11 | tee "$TMP/out"; collect "$TMP/out"
phase "$(fresh tom.trader)" atr09 | tee "$TMP/out"; collect "$TMP/out"
phase "$(fresh rob.risk)" atr10 | tee "$TMP/out"; collect "$TMP/out"

if [ "$route" != llama ]; then
  echo "FAIL  llm-gateway-eu runs LOCAL_ROUTE=${route:-?}: the answer cases need the real local model (start without IFP_LOCAL_ROUTE)"
  exit 1
fi
ok "llm-gateway-eu runs the real local model (LOCAL_ROUTE=llama)"

step "ACL-11 the restrictions and the portfolio overview of M-EU-001 (Client agent)"
phase "$(fresh clara.client)" acl11 | tee "$TMP/out"; collect "$TMP/out"
step "ARS-11 the suppliers, and the suppliers of the suppliers (Research agent)"
phase "$(fresh rita.research)" ars11 | tee "$TMP/out"; collect "$TMP/out"
step "ARS-14 the peers from the derived similarity edges (Research agent)"
phase "$(fresh rita.research)" ars14 | tee "$TMP/out"; collect "$TMP/out"
step "ARK-09 (answer half) a Research question put to the Risk agent"
phase "$(fresh rob.risk)" ark09 | tee "$TMP/out"; collect "$TMP/out"

if [ "${SKIP_ARK14:-0}" != 1 ]; then
  step "ARK-14 a view older than the Risk contract allows"
  pw="$($COMPOSE exec -T platform-db-eu printenv POSTGRES_PASSWORD | tr -d '\r')"
  sql() { $COMPOSE exec -T -e "PGPASSWORD=$pw" platform-db-eu psql -h 127.0.0.1 -U postgres -d registry -v ON_ERROR_STOP=1 -Atc "$1" | tr -d '\r'; }
  build="$(sql "SELECT build_id || ' ' || to_char(published_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') FROM reg.build WHERE projection = 'risk' AND wall_scope = 'eu-m001' AND status = 'live' AND time_mode = 'latest' ORDER BY live_at DESC LIMIT 1")"
  build_id="${build%% *}"; published="${build#* }"
  if [ -z "$build_id" ]; then
    bad "ARK-14 no live Risk build of eu-m001 in the registry"
  else
    rec_line="the live Risk build of eu-m001: $build_id, published $published"
    ok "$rec_line"
    builder="$($COMPOSE ps -q projection-builder-eu | head -n 1)"
    $COMPOSE stop projection-builder-eu >/dev/null 2>&1
    check "ARK-14 the refresh is stopped: projection-builder-eu is $(docker inspect -f '{{.State.Status}}' "$builder")" \
      test "$(docker inspect -f '{{.State.Status}}' "$builder")" = exited
    sql "BEGIN; ALTER TABLE reg.build DISABLE TRIGGER build_guard; UPDATE reg.build SET published_at = published_at - interval '8 days' WHERE build_id = '$build_id'; ALTER TABLE reg.build ENABLE TRIGGER build_guard; COMMIT;" >/dev/null
    now_published="$(sql "SELECT published_at FROM reg.build WHERE build_id = '$build_id'")"
    check "ARK-14 the build now reads as published 8 days ago ($now_published)" test -n "$now_published"
    phase "$(fresh rob.risk)" ark14 | tee "$TMP/out"; collect "$TMP/out"
    sql "BEGIN; ALTER TABLE reg.build DISABLE TRIGGER build_guard; UPDATE reg.build SET published_at = '$published' WHERE build_id = '$build_id'; ALTER TABLE reg.build ENABLE TRIGGER build_guard; COMMIT;" >/dev/null
    back="$(sql "SELECT to_char(published_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') FROM reg.build WHERE build_id = '$build_id'")"
    guard="$(sql "SELECT tgenabled FROM pg_trigger WHERE tgname = 'build_guard'")"
    check "ARK-14 restored: published_at $back again, the guard enabled ($guard)" test "$back" = "$published" -a "$guard" = O
    docker start "$builder" >/dev/null 2>&1
    for _ in $(seq 1 60); do
      [ "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$builder")" = healthy ] && break; sleep 2
    done
    check "ARK-14 projection-builder-eu started again: $(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$builder")" \
      test "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$builder")" = healthy
    $COMPOSE exec -T -e "PERSON_TOKEN=$(fresh rob.risk)" portal-eu python - turn < "$root/services/ask-service/checks/slice_check.py" \
      | tr -d '\r' | grep -E '^(ok|FAIL) +done:' | sed 's/^/      after: /' | tee "$TMP/out"
    check "ARK-14 after the restore the slice question is answered again" grep -q '^      after: ok' "$TMP/out"
  fi
fi

step "audit-service-eu: the trail is intact"
verify="$($COMPOSE exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r' | tail -n 1)"
check "audit verify (eu): $verify" sh -c "printf '%s' \"\$1\" | grep -qi 'intact'" _ "$verify"

echo
if [ "$failures" -eq 0 ]; then echo "answer checks with the real local model: no FAIL"; exit 0; fi
echo "answer checks with the real local model: $failures FAIL"
exit 1
