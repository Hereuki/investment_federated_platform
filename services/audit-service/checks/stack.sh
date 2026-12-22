#!/bin/sh
# Slice check of audit-service: run it while the whole platform is up.
#
#   sh services/audit-service/checks/stack.sh
#
# Needs Docker and a POSIX shell (Linux, macOS, Git Bash, WSL). It starts nothing, stops
# nothing and uses no host port: every step is "docker compose exec" in a container that is
# running already. It builds no image and leaves no container behind.
#
# What it checks, one line "ok" or "FAIL" each:
#
#   1  a test client writes question.received: session-service signs a session token for one
#      turn, ask-service sends the event with it, audit-service answers 201
#   2  the client reads the receipt: it files a refusal for that question (an answer without
#      a model, so nothing but audit-service is needed) and reads the receipt again
#   3  the anchor reader returns the chain's last hash: the last line audit-anchor keeps is at
#      or after the receipt's position, and the chain holds exactly that hash there
#      (python -m app.cli head --ask-anchor; waits for the next anchor, 60 seconds apart)
#   4  python -m app.cli verify ends with exit code 0 and reports "intact"
#
# It WRITES to the audit trail of the cell and nothing can take that back: two events
# (question.received, answer.filed) of a made-up person "person:<random uuid>", with the
# question text "Slice check of audit-service: ...", and the anchor that follows.
#
# Settings (environment variables):
#   CELL                 eu (default) or us
#   COMPOSE              the Compose command. Default: "docker compose --profile test", run
#                        from the repository root (project ifp).
#   AUDIT_SERVICE        Compose service names. Defaults: audit-service-<cell>,
#   ASK_SERVICE          ask-service-<cell>, session-service-<cell>.
#   SESSION_SERVICE
#   VIA                  exec (default): inside the running containers of ask-service and
#                        session-service. run: in one-off containers of the same two services
#                        ("docker compose run --rm --no-deps"), for a stack in which they are
#                        not running; these containers are removed when they end.
#   WALL_SCOPE           the wall scope the session token names. Default: <cell>-public if the
#                        policy data of the audit-service image registers it, else the first
#                        registered scope of the cell that is not the all-walls scope.
#   ANCHOR_WAIT_SECONDS  how long check 3 waits for the anchor. Default: 180
#
# Exit code 0 only when all four hold.

set -u

cd "$(dirname "$0")/../../.." || exit 1

# Git Bash would turn "/app" in an argument into a Windows path.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

CELL=${CELL:-eu}
COMPOSE=${COMPOSE:-docker compose --profile test}
AUDIT=${AUDIT_SERVICE:-audit-service-$CELL}
ASK=${ASK_SERVICE:-ask-service-$CELL}
SESSION=${SESSION_SERVICE:-session-service-$CELL}
VIA=${VIA:-exec}
WALL_SCOPE=${WALL_SCOPE:-}
ANCHOR_WAIT=${ANCHOR_WAIT_SECONDS:-180}
CLIENT=services/audit-service/checks/stack_client.py

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }

# The value of "name=value" in the output of a step; the last line of it as the reason.
value() { printf '%s\n' "$1" | tr -d '\r' | sed -n "s/^$2=//p" | head -n 1; }
reason() { printf '%s\n' "$1" | tr -d '\r' | sed '/^[[:space:]]*$/d' | tail -n 1; }

# inside <service> <part> [-e NAME=value ...]: one part of the client in a running container.
inside() {
    service=$1
    part=$2
    shift 2
    $COMPOSE exec -T "$@" "$service" python - "$part" < "$CLIENT" 2>&1
}

# caller <service> <part> [-e NAME=value ...]: the same for ask-service and session-service.
caller() {
    if [ "$VIA" = "run" ]; then
        service=$1
        part=$2
        shift 2
        $COMPOSE run --rm --no-deps -T "$@" "$service" python - "$part" < "$CLIENT" 2>&1
    else
        inside "$@"
    fi
}

# ---------------------------------------------------------------- 1 and 2: write, receipt

answer_seq=""
written=0
scope=$(inside "$AUDIT" scope -e "CHECK_WALL_SCOPE=$WALL_SCOPE")
scope_id=$(value "$scope" scope_id)
if [ -z "$scope_id" ]; then
    fail "question.received not written: no session token can be made. $(reason "$scope")"
else
    minted=$(caller "$SESSION" mint -e "CHECK_SCOPE_ID=$scope_id" -e "CHECK_WALLS=$(value "$scope" walls)")
    token=$(value "$minted" token)
    if [ -z "$token" ]; then
        fail "question.received not written: $SESSION gave no session token. $(reason "$minted")"
    else
        asked=$(caller "$ASK" question -e "CHECK_TOKEN=$token")
        if [ "$(value "$asked" question)" = "ok" ]; then
            written=1
            ok "question.received written by a test client ($ASK, session token of wall scope $scope_id): $(value "$asked" event_id) at position $(value "$asked" seq)"
        else
            fail "question.received not written. $(reason "$asked")"
        fi
        if [ "$(value "$asked" receipt)" = "ok" ]; then
            answer_seq=$(value "$asked" answer_seq)
            ok "receipt read again: answer reference $(value "$asked" answer_ref), position $answer_seq, chain hash $(value "$asked" chain_hash)"
        elif [ "$written" = "1" ]; then
            fail "receipt not read. $(reason "$asked")"
        fi
    fi
fi
[ "$written" = "1" ] || fail "receipt not read: there is no question to file an answer for"

# ---------------------------------------------------------------- 3: the anchor reader

anchor=$(inside "$AUDIT" anchored -e "CHECK_SEQ=$answer_seq" -e "CHECK_WAIT_SECONDS=$ANCHOR_WAIT")
anchor_seq=$(value "$anchor" anchor_seq)
if [ -n "$anchor_seq" ]; then
    ok "the anchor reader returns the chain's last hash: position $anchor_seq, hash $(value "$anchor" anchor_hash) (chain now at $(value "$anchor" head_seq), waited $(value "$anchor" waited) s)"
else
    fail "the anchor reader does not return the chain's last hash. $(reason "$anchor")"
fi

# ---------------------------------------------------------------- 4: verify

verify=$($COMPOSE exec -T "$AUDIT" python -m app.cli verify 2>/dev/null)
code=$?
summary=$(printf '%s\n' "$verify" | tr -d '\r' | sed '/^[[:space:]]*$/d' | tail -n 1)
case "$summary" in
*'"result": "intact"'*) intact=1 ;;
*) intact=0 ;;
esac
if [ "$code" = "0" ] && [ "$intact" = "1" ]; then
    ok "python -m app.cli verify reports \"intact\": $summary"
elif [ "$code" = "1" ]; then
    fail "python -m app.cli verify ended with exit code 1 (findings): $summary"
    printf '%s\n' "$verify" | tr -d '\r' | sed '$d' | head -n 20 | sed 's/^/      /'
else
    fail "python -m app.cli verify could not run in $AUDIT (exit code $code)"
fi

if [ "$failed" = "0" ]; then
    printf '\nAll checks hold.\n'
    exit 0
fi
printf '\n%s check(s) failed.\n' "$failed"
exit 1
