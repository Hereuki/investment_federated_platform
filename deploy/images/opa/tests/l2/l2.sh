#!/bin/sh
# L2 checks of ifp/opa: POL-19, POL-20, POL-21 (docs/test-plans/policy-bundle.md).
# Needs Docker and a POSIX shell (Linux, macOS, Git Bash, WSL). From the repository root:
#
#   sh deploy/images/opa/tests/l2/l2.sh            the "preview" image (bundle rendered from policy/)
#   sh deploy/images/opa/tests/l2/l2.sh runtime    the image the stack runs (generated/policy/)
#
# It starts its own Compose project (ifp-t07-opa-l2-<target>) on a closed network with no
# published port, and removes it again at the end. It never touches the platform's project.
#
#   pol19  writes to OPA's interface are refused; decisions afterwards unchanged (l2_checks.py)
#   pol20  the container becomes healthy by the probe baked into the image; the probe exits 1
#          when nothing listens and 0 when the server is up
#   pol21  read-only root file system; runs as uid 1000, set in the image
#
# Exit code 0 when every check holds, 1 otherwise.

set -u
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/../../../../.." || exit 1

TARGET=${1:-preview}
case "$TARGET" in preview|runtime) ;; *) echo "usage: l2.sh [preview|runtime]"; exit 2 ;; esac
PROJECT="ifp-t07-opa-l2-$TARGET"
IMAGE="ifp/opa:l2-$TARGET"
COMPOSE="docker compose -p $PROJECT -f deploy/images/opa/tests/l2/compose.yaml"
PROBE='r := http.send({"method":"GET","url":"http://127.0.0.1:8181/health","raise_error":false}); r.status_code == 200'

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }

cleanup() { $COMPOSE down -v --remove-orphans >/dev/null 2>&1; }
trap cleanup EXIT INT TERM

export OPA_TARGET="$TARGET"
if [ "$TARGET" = preview ]; then
    export CHECK_DECISIONS=1
    tmp=$(mktemp -d)
    dest=$tmp
    # Git Bash: the Docker client is a Windows program and wants a Windows path.
    command -v cygpath >/dev/null 2>&1 && dest=$(cygpath -w "$tmp")
    docker build -q -f deploy/images/opa/Dockerfile --target bundle-export --output "type=local,dest=$dest" . >/dev/null || exit 1
    EXPECTED_REVISION=$(sed -n 's/.*"revision": *"\([^"]*\)".*/\1/p' "$tmp/bundle/.manifest")
    export EXPECTED_REVISION
    rm -rf "$tmp"
    if [ -n "$EXPECTED_REVISION" ]; then ok "the rendered bundle's revision is $EXPECTED_REVISION"
    else fail "the rendered bundle's revision could not be read"; fi
else
    export CHECK_DECISIONS=0
    export EXPECTED_REVISION=""
fi

$COMPOSE build opa || exit 1

# ---- pol20: healthy by the image's own probe
if $COMPOSE up -d --wait --wait-timeout 180 opa; then
    ok "pol20 the container became healthy by the probe baked into the image"
else
    fail "pol20 the container did not become healthy"
fi
cid=$($COMPOSE ps -q opa)

test_cmd=$(docker image inspect --format '{{json .Config.Healthcheck.Test}}' "$IMAGE")
case "$test_cmd" in
    *'"/opa","eval","--fail"'*'r := http.send'*) ok "pol20 the image holds the two-step probe of topology.yaml" ;;
    *) fail "pol20 the image's probe is not the two-step probe: $test_cmd" ;;
esac
if docker exec "$cid" /opa eval --fail "$PROBE" >/dev/null 2>&1; then
    ok "pol20 the probe exits 0 with the server up"
else
    fail "pol20 the probe does not exit 0 with the server up"
fi
if docker run --rm --network none --entrypoint /opa "$IMAGE" eval --fail "$PROBE" >/dev/null 2>&1; then
    fail "pol20 the probe exits 0 with nothing listening"
else
    ok "pol20 the probe exits 1 with nothing listening"
fi

# ---- pol19 and the decisions
if $COMPOSE run --rm checks; then
    ok "pol19 l2_checks.py"
else
    fail "pol19 l2_checks.py"
fi

# ---- pol21: read-only, not root
facts=$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}} {{.Config.User}} {{.State.Health.Status}}' "$cid")
[ "$facts" = "true 1000:1000 healthy" ] && ok "pol21 read-only root, user 1000:1000, healthy ($facts)" \
    || fail "pol21 expected 'true 1000:1000 healthy', got '$facts'"
image_user=$(docker image inspect --format '{{.Config.User}}' "$IMAGE")
[ "$image_user" = "1000:1000" ] && ok "pol21 the image itself sets user 1000:1000" \
    || fail "pol21 the image sets user '$image_user'"
uids=$(docker top "$cid" 2>/dev/null | awk 'NR > 1 { print $1 }' | sort -u)
[ "$uids" = "1000" ] && ok "pol21 every process runs as uid 1000" \
    || fail "pol21 processes run as uid: $uids"

printf '\n%s failed\n' "$failed"
[ "$failed" -eq 0 ]
