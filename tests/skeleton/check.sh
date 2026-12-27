#!/bin/sh
# The skeleton checks in one go, on the running platform (written for the skeleton of branch 01,
# kept for part 1, the only running-stack check of CPS-06, CPS-23 and CPS-29). Needs Docker
# and a POSIX shell (Linux, macOS, Git Bash, WSL).
#
#   sh tests/skeleton/check.sh                     project "ifp"
#   PROJECT=ifp-main sh tests/skeleton/check.sh    another project name
#
# Start the platform first and wait for the welcome text. The script changes nothing in the
# platform. It reads the state of the containers, starts the check containers of
# tests/skeleton/compose.yaml and removes them again.
#
#   1  all healthy   every container of the default start exists, every service is running
#                    and healthy, every job ended with code 0, nothing restarts, nothing
#                    was stopped for lack of memory, every volume in use has a name (since
#                    branch 53 also STL-16 of steward-loader.md: the steward loaders end with
#                    code 0 and the four steward instances are healthy, their probe /readyz)
#   2  ports         only 127.0.0.1:8080, 8081, 8082, 8090 and 8091 are published
#   3  barriers      allowed pairs connect, forbidden pairs do not (by name); every name
#                    asked for is a service of the platform, so a misspelt name fails
#   4  barriers      forbidden pairs do not connect by IP address either
#   5  front door    the web application, the portal API without a session, sign-in pages
#                    of realm ifp, a demo sign-in
#   6  no admin      Keycloak has no administrator account
#
# Exit code 0 when every check holds, 1 otherwise.

set -u

cd "$(dirname "$0")/../.." || exit 1

PROJECT="${PROJECT:-ifp}"
PLATFORM="docker compose -p $PROJECT"
# The check containers join the network views of this project's containers (compose.yaml).
export IFP_PROJECT="$PROJECT"
CHECKS="docker compose -f tests/skeleton/compose.yaml"
EXPECTED_PORTS="127.0.0.1:8080 127.0.0.1:8081 127.0.0.1:8082 127.0.0.1:8090 127.0.0.1:8091"

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }
title() { printf '\n== %s\n' "$1"; }

# ---------------------------------------------------------------------------------------
title "1 all healthy"

states=$($PLATFORM ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}')
if [ -z "$states" ]; then
    fail "no container of the platform exists. Start it first: docker compose up --build"
    exit 1
fi
total=$(printf '%s\n' "$states" | wc -l | tr -d ' ')
healthy=$(printf '%s\n' "$states" | grep -c '|running|healthy|')
done_jobs=$(printf '%s\n' "$states" | grep -c '|exited||0$')
wrong=$(printf '%s\n' "$states" | grep -v -e '|running|healthy|' -e '|exited||0$')
if [ -z "$wrong" ]; then
    ok "$total containers: $healthy services running and healthy, $done_jobs jobs ended with code 0"
else
    fail "these containers are not healthy or did not end with code 0 (service|state|health|exit code):"
    printf '%s\n' "$wrong" | sed 's/^/        /'
fi

# Every service of the default start must have a container. The image-* services only build
# an image (scale 0) and never have one.
expected=$($PLATFORM config --services | tr -d '\r' | grep -v '^image-' | sort)
present=$(printf '%s\n' "$states" | cut -d'|' -f1 | sort -u)
missing=$(printf '%s\n' "$expected" | while read -r name; do
    printf '%s\n' "$present" | grep -qx "$name" || printf '%s\n' "$name"; done)
extra=$(printf '%s\n' "$present" | while read -r name; do
    printf '%s\n' "$expected" | grep -qx "$name" || printf '%s\n' "$name"; done)
if [ -z "$missing" ] && [ -z "$extra" ] && [ "$total" = "$(printf '%s\n' "$expected" | wc -l | tr -d ' ')" ]; then
    ok "the containers are exactly the $total services and jobs of the default start"
else
    fail "the containers are not the ones of the default start ($total containers)"
    [ -z "$missing" ] || printf '%s\n' "$missing" | sed 's/^/        no container: /'
    [ -z "$extra" ] || printf '%s\n' "$extra" | sed 's/^/        not in the default start: /'
fi

ids=$($PLATFORM ps -a -q)
# shellcheck disable=SC2086
inspected=$(docker inspect --format '{{.Name}} restarts={{.RestartCount}} out_of_memory={{.State.OOMKilled}}' $ids)
restarted=$(printf '%s\n' "$inspected" | grep -v 'restarts=0 ')
killed=$(printf '%s\n' "$inspected" | grep 'out_of_memory=true')
if [ -z "$restarted" ]; then ok "no container was restarted"; else
    fail "these containers were restarted:"; printf '%s\n' "$restarted" | sed 's/^/        /'; fi
if [ -z "$killed" ]; then ok "no container was stopped for lack of memory"; else
    fail "these containers were stopped for lack of memory:"; printf '%s\n' "$killed" | sed 's/^/        /'; fi

# Named volumes only. An image can declare a volume path itself; when no named volume and no
# memory file system covers it, Docker makes a volume whose name is 64 hex digits, at every
# start, and "docker compose down" leaves it behind (topology.yaml, declared_volumes).
# shellcheck disable=SC2086
unnamed=$(docker inspect --format '{{$c := .Name}}{{range .Mounts}}{{println $c .Type .Name .Destination}}{{end}}' $ids \
    | grep -E '^[^ ]+ volume [0-9a-f]{64} ')
if [ -z "$unnamed" ]; then ok "every volume in use has a name"; else
    fail "these containers use a volume without a name (container, type, volume, path):"
    printf '%s\n' "$unnamed" | sed 's/^/        /'; fi

# ---------------------------------------------------------------------------------------
title "2 published ports"

running=$($PLATFORM ps -q)
# shellcheck disable=SC2086
published=$(docker inspect --format '{{range $port, $binds := .NetworkSettings.Ports}}{{range $binds}}{{.HostIp}}:{{.HostPort}}{{"\n"}}{{end}}{{end}}' $running \
    | grep . | sort -u | tr '\n' ' ' | sed 's/ $//')
if [ "$published" = "$EXPECTED_PORTS" ]; then
    ok "published on the host: $published, and nothing else"
else
    fail "published on the host: '$published'. Expected exactly: '$EXPECTED_PORTS'"
fi

# ---------------------------------------------------------------------------------------
title "3 barriers by name, and 5 front door"

# A "deny" by name also holds when the name does not exist at all. So every name the check
# containers ask for must be a service of the platform (part 1 showed that each of those has
# a container). Then "the name does not resolve" can only mean: not on a shared network.
asked=$(grep -o -E '(allow|deny)=[A-Za-z0-9.-]+:[0-9]+' tests/skeleton/compose.yaml \
    | sed -E 's/^(allow|deny)=//; s/:[0-9]+$//' | sort -u \
    | grep -v -E '^([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+|example\.com|localhost)$')
unknown=$(printf '%s\n' "$asked" | while read -r name; do
    printf '%s\n' "$expected" | grep -qx "$name" || printf '%s\n' "$name"; done)
if [ -n "$asked" ] && [ -z "$unknown" ]; then
    ok "every name the checks ask for is a service of the platform ($(printf '%s\n' "$asked" | wc -l | tr -d ' ') names)"
else
    fail "these names in tests/skeleton/compose.yaml are no service of the platform:"
    printf '%s\n' "$unknown" | sed 's/^/        /'
fi

# All check containers start side by side and end on their own.
if ! $CHECKS up --build >/dev/null 2>&1; then
    fail "the check containers did not start (docker compose -f tests/skeleton/compose.yaml up --build)"
fi
for line in $($CHECKS ps -a --format '{{.Service}}={{.ExitCode}}' | sort); do
    service=${line%=*}
    output=$($CHECKS logs --no-log-prefix "$service" 2>&1)
    if [ "${line#*=}" = "0" ]; then
        ok "$service ($(printf '%s\n' "$output" | grep -c '^ok ') lines hold)"
    else
        fail "$service"
        printf '%s\n' "$output" | grep -v '^ok ' | sed 's/^/        /'
    fi
done
if [ "$($CHECKS ps -a -q | wc -l | tr -d ' ')" != "$($CHECKS config --services | wc -l | tr -d ' ')" ]; then
    fail "not every check container ran"
fi

# ---------------------------------------------------------------------------------------
title "4 barriers by IP address"

# deny_by_address <check service> <target service>:<port> ...
# Every address the target has, on each of its networks, must be closed for the caller.
deny_by_address() {
    caller=$1
    shift
    expectations=""
    for target in "$@"; do
        found=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$PROJECT-${target%:*}-1")
        if [ -z "$found" ]; then
            fail "$caller: the addresses of ${target%:*} could not be read"
        fi
        for address in $found; do
            expectations="$expectations deny=$address:${target#*:}"
        done
    done
    # shellcheck disable=SC2086
    if output=$($CHECKS run --rm -T "$caller" $expectations 2>&1); then
        ok "$caller cannot open any address of: $*"
    else
        fail "$caller reaches an address of: $*"
        printf '%s\n' "$output" | grep -v '^ok ' | sed 's/^/        /'
    fi
}

deny_by_address from-agent-eu serving-db-eu:5432 record-db-eu:5432 platform-db-eu:5432 agent-risk-m001-eu:8000 query-api-us:8000
deny_by_address from-agent-us serving-db-us:5432 serving-db-eu:5432 ask-service-eu:8000
deny_by_address from-portal-eu serving-db-eu:5432 query-api-eu:8000 portal-db-us:5432
deny_by_address from-slot-us record-db-us:5432 serving-db-eu:5432
deny_by_address from-sample-system-us keycloak:8080 systems-query-us:8000
deny_by_address from-local-llm-eu local-llm-us:8000 llm-egress-eu:8000

# ---------------------------------------------------------------------------------------
title "6 no administrator account in Keycloak"

users=$($PLATFORM exec -T identity-db psql -U postgres -d keycloak -At -c \
    "select r.name || '=' || count(u.id) from realm r left join user_entity u on u.realm_id = r.id group by r.name order by 1" 2>&1 | tr '\n' ' ')
case "$users" in
    *"master=0"*) ok "users per realm: $users" ;;
    *) fail "users per realm: $users (expected master=0)" ;;
esac

$CHECKS down >/dev/null 2>&1

printf '\n'
if [ "$failed" -eq 0 ]; then
    printf 'skeleton checks: all hold\n'
    exit 0
fi
printf 'skeleton checks: %s FAILED\n' "$failed"
exit 1
