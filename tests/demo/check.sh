#!/bin/sh
# The end-to-end demo in one go. Needs Docker and a POSIX shell (Linux, macOS, Git Bash, WSL).
#
#   sh tests/demo/check.sh
#
# Start the platform first ("docker compose up --build -d") and wait until it is up. The
# script asks the demo question through the front door like a browser, then checks the
# recorded side in the EU cell:
#
#   1  the demo      sign-in, the Risk agent in eu-m001, the demo question answered on the
#                    stub model route, first fact Momentum -0.12, a receipt; two refusals;
#                    another person cannot read the turn (tests/demo/demo_check.py)
#   2  the receipt   the receipt reference is the answer.filed event of that turn in the
#                    audit trail, and the turn's events are all there
#   3  the trail     "python -m app.cli verify" of audit-service-eu reports intact
#
# It changes nothing in the platform but adds one turn to the audit trail of the EU cell.
# Exit code 0 when every check holds, 1 otherwise.

set -u

cd "$(dirname "$0")/../.." || exit 1

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }
title() { printf '\n== %s\n' "$1"; }

if [ -z "$(docker compose ps -q edge 2>/dev/null)" ]; then
    echo "The platform is not running. Start it first: docker compose up --build -d"
    exit 1
fi

# ---------------------------------------------------------------------------------------
title "1 the demo, through the front door"

output=$(docker compose -f tests/demo/compose.yaml run --build --rm -T demo 2>&1)
code=$?
printf '%s\n' "$output" | grep -E '^(PASS|FAIL|INFO)' | sed 's/^/    /'
if [ "$code" = 0 ]; then ok "the demo passed"; else
    fail "the demo did not pass (exit code $code)"
    printf '%s\n' "$output" | grep -vE '^(PASS|FAIL|INFO|RESULT)' | tail -n 20 | sed 's/^/        /'
fi
result=$(printf '%s\n' "$output" | sed -n 's/^RESULT //p' | tail -n 1)
turn=$(printf '%s' "$result" | sed -n 's/.*"turn_id": "\(trn_[0-9a-f]*\)".*/\1/p')
receipt=$(printf '%s' "$result" | sed -n 's/.*"receipt_ref": "\(evt_[0-9a-f]*\)".*/\1/p')

# ---------------------------------------------------------------------------------------
title "2 the receipt resolves in the audit trail"

if [ -z "$turn" ] || [ -z "$receipt" ]; then
    fail "no turn id or receipt reference came back from the demo"
else
    filed=$(docker compose exec -T audit-db-eu psql -U postgres -d audit -At -c \
        "select event_type || '|' || turn_id || '|' || wall_scope from aud.event where event_id = '$receipt'" | tr -d '\r')
    if [ "$filed" = "answer.filed|$turn|eu-m001" ]; then
        ok "receipt $receipt is the answer.filed event of turn $turn in eu-m001"
    else
        fail "receipt $receipt does not resolve to the answer of turn $turn (found: '$filed')"
    fi
    types=$(docker compose exec -T audit-db-eu psql -U postgres -d audit -At -c \
        "select string_agg(distinct event_type, ' ' order by event_type) from aud.event where turn_id = '$turn'" | tr -d '\r')
    want="answer.filed model.call.closed model.call.opened query.closed query.opened question.received run.closed run.opened session.closed session.opened"
    if [ "$types" = "$want" ]; then ok "the turn's events are recorded: $types"; else
        fail "the turn's events are not all recorded: '$types'"; fi
fi

# ---------------------------------------------------------------------------------------
title "3 the audit trail of the EU cell is intact"

verify=$(docker compose exec -T audit-service-eu python -m app.cli verify 2>&1 | tr -d '\r')
code=$?
summary=$(printf '%s\n' "$verify" | grep '"summary"' | tail -n 1)
if [ "$code" = 0 ] && printf '%s' "$summary" | grep -q '"result": "intact"'; then ok "verify: $summary"; else
    fail "verify did not report intact (exit code $code)"
    printf '%s\n' "$verify" | tail -n 10 | sed 's/^/        /'
fi

printf '\n'
if [ "$failed" = 0 ]; then
    echo "demo checks: all hold"
    exit 0
fi
echo "demo checks: $failed failed"
exit 1
