#!/usr/bin/env bash
# DBO-09, DBO-11 and DBO-12 (docs/test-plans/db-portal.md, level L4; written in branch 39) on a
# RUNNING platform, cell EU. Run it AFTER the browser suite (DBO-09 needs signed-in sessions to
# judge), on a platform NOBODY ELSE USES (DBO-12 stops portal-db-eu for about a minute):
#
#   sh portal/api/checks/stack_dbo.sh
#   COMPOSE="docker compose -p <project>" sh portal/api/checks/stack_dbo.sh
#   CASES="dbo09 dbo11" sh portal/api/checks/stack_dbo.sh     (leave out DBO-12, changes nothing)
#
#   dbo09  pg_dump of the database portal (data only, as the local superuser inside portal-db-eu,
#          read-only) searched for token-shaped strings: a JSON web token (eyJ... . eyJ... .) in
#          clear, or inside any bytea value read as bytes, or "Bearer ". None may be readable: the
#          stored tokens are sealed with AES-256-GCM (portal/api/accounts/crypto.py). Not vacuous:
#          at least one web session with both sealed token columns must be there.
#   dbo11  the running containers on the portal database's network of the project: exactly
#          portal-eu and portal-db-eu (portal-migrate-eu has exited; L1 checks the table:
#          tests/compose/test_call_matrix.py)
#   dbo12  portal-db-eu stopped: portal-eu's /api/readyz is 503 and names portal_db; every other
#          container of the project that was healthy stays healthy for 30 s; portal-db-eu started
#          again, healthy, and portal-eu is ready again
#
# One line "ok" or "FAIL" per check; exit code 0 only when every check holds.
set -u
export MSYS_NO_PATHCONV=1

COMPOSE="${COMPOSE:-docker compose}"
CASES="${CASES:-dbo09 dbo11 dbo12}"
failures=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failures=$((failures + 1)); }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else bad "$what"; fi; }
cid() { $COMPOSE ps -a -q "$1" | head -n 1; }
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$1" 2>/dev/null; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
readyz() { docker exec "$(cid portal-eu)" python -c "import httpx; r = httpx.get('http://127.0.0.1:8000/api/readyz', headers={'Host': 'localhost'}, timeout=30); print(r.status_code, r.text)" 2>&1 | tr -d '\r'; }

for case in $CASES; do
  echo; echo "== $case"
  case "$case" in
    dbo09)
      $COMPOSE exec -T portal-db-eu pg_dump -U postgres -d portal --data-only --no-owner > "$TMP/portal.sql" 2>"$TMP/dump.err"
      check "pg_dump of the database portal ($(wc -l < "$TMP/portal.sql") lines)" test -s "$TMP/portal.sql"
      sessions="$($COMPOSE exec -T portal-db-eu psql -U postgres -d portal -Atc "SELECT count(*) FROM accounts_websession WHERE length(access_token_enc) > 28 AND length(refresh_token_enc) > 28" | tr -d '\r')"
      check "DBO-09 there are stored tokens to judge: $sessions web session(s) with both sealed token columns" \
        test "${sessions:-0}" -gt 0
      # A token in clear: eyJ...eyJ... with a dot between (a JSON web token), or "Bearer ". A token
      # stored unsealed in a bytea column: the same bytes in pg_dump's hex form (65794a = "eyJ",
      # 2e = "."). A sealed value is random bytes; that sequence does not occur in it by chance.
      clear="$(grep -c -E 'eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.|Bearer ' "$TMP/portal.sql")"
      inside="$(grep -c -E '65794a([0-9a-f]{2}){8,}2e65794a' "$TMP/portal.sql")"
      blobs="$(grep -o -E '\\\\x[0-9a-f]{2,}' "$TMP/portal.sql" | wc -l | tr -d ' ')"
      check "DBO-09 no token-shaped string in clear in the dump (${clear:-?} found)" test "${clear:-1}" = 0
      check "DBO-09 no token inside any of the ${blobs:-?} bytea values read as bytes (${inside:-?} found): the tokens are sealed" \
        test "${inside:-1}" = 0 -a "${blobs:-0}" -gt 0 ;;
    dbo11)
      net="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$(cid portal-db-eu)" | tr ' ' '\n' | grep -- '_eu-portal-db$')"
      members="$(docker network inspect -f '{{range .Containers}}{{.Name}} {{end}}' "$net" | tr ' ' '\n' | grep -v '^$' \
        | sed -E 's/^.*[-_](portal-db-eu|portal-eu|portal-migrate-eu)[-_][0-9]+$/\1/' | sort | tr '\n' ' ')"
      check "DBO-11 the only running containers on $net: ${members}" test "$members" = "portal-db-eu portal-eu " ;;
    dbo12)
      db="$(cid portal-db-eu)"
      before="$($COMPOSE ps -q | while read -r c; do [ "$c" = "$db" ] && continue; [ "$(health "$c")" = healthy ] && echo "$c"; done | sort)"
      count="$(printf '%s\n' "$before" | grep -c .)"
      $COMPOSE stop portal-db-eu >/dev/null 2>&1
      check "portal-db-eu is stopped ($(docker inspect -f '{{.State.Status}}' "$db"))" test "$(docker inspect -f '{{.State.Status}}' "$db")" = exited
      ready=""
      for _ in $(seq 1 30); do ready="$(readyz)"; case "$ready" in 503*) break;; esac; sleep 2; done
      echo "      | portal-eu /api/readyz: $ready"
      check "DBO-12 portal-eu reports not ready (503) and names portal_db" \
        sh -c "printf '%s' '$ready' | grep -q '^503 .*\"portal_db\": *false'"
      sleep 30
      sick="$(printf '%s\n' "$before" | while read -r c; do [ -n "$c" ] && [ "$(health "$c")" != healthy ] && docker inspect -f '{{.Name}}' "$c"; done)"
      check "DBO-12 the $count other healthy containers stay healthy for 30 s${sick:+ (not: $sick)}" test -z "$sick" -a "$count" -gt 20
      docker start "$db" >/dev/null 2>&1
      for _ in $(seq 1 60); do [ "$(health "$db")" = healthy ] && break; sleep 2; done
      check "portal-db-eu is healthy again" test "$(health "$db")" = healthy
      for _ in $(seq 1 30); do ready="$(readyz)"; case "$ready" in 200*) break;; esac; sleep 2; done
      check "portal-eu is ready again (${ready%% *})" sh -c "printf '%s' '$ready' | grep -q '^200 '" ;;
    *) bad "unknown case $case" ;;
  esac
done

echo
if [ "$failures" -eq 0 ]; then echo "DBO cases on the platform: all ok"; exit 0; fi
echo "DBO cases on the platform: $failures FAIL"
exit 1
