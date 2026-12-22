#!/bin/sh
# The real embedding server on a volume of fetched model files. Needs Docker and a POSIX
# shell (Linux, macOS, Git Bash, WSL). It needs no internet. Without a POSIX shell use
# compose.yaml in this folder: it runs part 4 with one command.
#
#   sh tests/embedding/check.sh
#
# It needs a volume that model-fetch has filled:
#   - the volume of the platform, ifp_models, after the platform was started once (default);
#   - or the volume services/model-fetch/checks/real.sh keeps with KEEP_VOLUME=1:
#       MODELS_VOLUME=mfcheck-models sh tests/embedding/check.sh
# The volume is mounted read-only and is not changed. The platform does not have to run.
# Every name the script makes starts with PREFIX (default "embcheck-"). At the end it removes
# what it made. It never removes the volume.
#
#   1  start        two servers start as the Compose files of the platform start
#                   embedding-<cell> (same image, command, HF_HUB_OFFLINE=1, read-only volume,
#                   768 MiB), on a network with no route out; the health check of the
#                   platform passes in both (EMB-01, EMB-14)
#   2  no download  the log of the server names no download; from inside the server no
#                   connection opens to the internet (EMB-09), while the same command does
#                   open one to the server itself; a third server with no network at all
#                   gets healthy too
#   3  read-only    the volume is mounted read-only; writing a file and changing one fail
#                   inside the server with "Read-only file system"; no file of the volume
#                   changed
#   4  checks       run_checks.py: 384 numbers, length 1, the same text gives the same
#                   vector (two calls, alone and in a batch, two servers), near and far
#                   sentences, a long text, the batch limits (EMB-02 to EMB-05)
#
# Settings (environment variables):
#   PREFIX          start of every name this script makes. Default: embcheck-
#   MODELS_VOLUME   the volume with the model files. Default: ifp_models
#
# Exit code 0 when every check holds, 1 otherwise.

set -u

cd "$(dirname "$0")/../.." || exit 1

# Git Bash would turn "/models" in an argument into a Windows path.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

PREFIX=${PREFIX:-embcheck-}
MODELS_VOLUME=${MODELS_VOLUME:-ifp_models}

# As in docs/contracts/topology.yaml, service embedding-<cell>.
SERVER_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-1.10
MODEL_FOLDER=/models/embedding/bge-small-en-v1.5
MEMORY=768m

CHECKS_IMAGE=${PREFIX}embedding-checks
NETWORK=${PREFIX}embed
SERVER_1=${PREFIX}embedding-1
SERVER_2=${PREFIX}embedding-2
SERVER_3=${PREFIX}embedding-no-network
RUNNER=${PREFIX}embedding-checks-run

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }
note() { printf '      %s\n' "$1"; }
title() { printf '\n== %s\n' "$1"; }

cleanup() {
    docker rm -f "$RUNNER" "$SERVER_1" "$SERVER_2" "$SERVER_3" >/dev/null 2>&1
    docker network rm "$NETWORK" >/dev/null 2>&1
    docker image rm "$CHECKS_IMAGE" >/dev/null 2>&1
}
trap cleanup EXIT
trap 'exit 1' INT TERM

# start_server <name> <network>
start_server() {
    docker run -d --name "$1" --network "$2" --memory "$MEMORY" --restart no \
        -e HF_HUB_OFFLINE=1 \
        --mount "type=volume,source=$MODELS_VOLUME,target=/models,readonly" \
        "$SERVER_IMAGE" --model-id "$MODEL_FOLDER" --hostname 0.0.0.0 --port 8000 >/dev/null
}

# The health check of the platform (docs/contracts/topology.yaml, healthchecks.tei), run the
# way Docker runs it: bash, by name, with this one script. healthy <name> is true when it
# passes.
healthy() {
    docker exec "$1" bash -c 'exec 3<>/dev/tcp/127.0.0.1/8000 && printf '\''GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n'\'' >&3 && read -r line <&3 && case "$line" in *'\'' 200 '\''*) exit 0;; *) exit 1;; esac' >/dev/null 2>&1
}

# wait_healthy <name> : up to 300 seconds, the start period of the platform's check.
wait_healthy() {
    waited=0
    while [ "$waited" -lt 300 ]; do
        if healthy "$1"; then return 0; fi
        [ "$(docker inspect --format '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ] || return 1
        sleep 1
        waited=$((waited + 1))
    done
    return 1
}

volume_listing() {
    docker run --rm --network none --read-only --entrypoint python \
        --mount "type=volume,source=$MODELS_VOLUME,target=/models,readonly" "$CHECKS_IMAGE" -c "import os
lines = []
for folder, _, names in os.walk('/models'):
    for name in names:
        path = os.path.join(folder, name)
        state = os.lstat(path)
        lines.append(f'{os.path.relpath(path, \"/models\")} {state.st_size} {state.st_mtime_ns}')
print('\n'.join(sorted(lines)))"
}

# ---------------------------------------------------------------------------------------
title "0 the volume and the image of the checks"

if ! docker volume inspect "$MODELS_VOLUME" >/dev/null 2>&1; then
    fail "there is no volume $MODELS_VOLUME. Start the platform once, or run services/model-fetch/checks/real.sh with KEEP_VOLUME=1 and name its volume in MODELS_VOLUME."
    exit 1
fi
if docker build -q -f tests/embedding/Dockerfile -t "$CHECKS_IMAGE" . >/dev/null; then
    ok "built $CHECKS_IMAGE"
else
    fail "the image of the checks could not be built"
    exit 1
fi
before=$(volume_listing)
if printf '%s\n' "$before" | grep -q '^\.complete ' \
    && [ "$(printf '%s\n' "$before" | grep -c '^embedding/bge-small-en-v1\.5/')" = "8" ]; then
    ok "the volume $MODELS_VOLUME holds .complete and the 8 files of the embedding model"
else
    fail "the volume $MODELS_VOLUME does not hold .complete and the 8 files of the embedding model: model-fetch did not finish on it"
    exit 1
fi

# ---------------------------------------------------------------------------------------
title "1 start on a network with no route out"

docker network create --internal "$NETWORK" >/dev/null || { fail "the network $NETWORK could not be made"; exit 1; }
started=$(date +%s)
start_server "$SERVER_1" "$NETWORK"
start_server "$SERVER_2" "$NETWORK"
for server in "$SERVER_1" "$SERVER_2"; do
    if wait_healthy "$server"; then
        ok "$server: the health check of the platform passes ($(($(date +%s) - started)) seconds after the start)"
    else
        fail "$server did not get healthy"
        docker logs "$server" 2>&1 | tail -n 8 | sed 's/^/        /'
    fi
done
if [ "$failed" -ne 0 ]; then exit 1; fi

# ---------------------------------------------------------------------------------------
title "2 no download, no route out"

logs=$(docker logs "$SERVER_1" 2>&1)
if printf '%s\n' "$logs" | grep -q -i 'download'; then
    fail "the log of $SERVER_1 names a download:"
    printf '%s\n' "$logs" | grep -i 'download' | head -n 5 | sed 's/^/        /'
else
    ok "the log of $SERVER_1 names no download ($(printf '%s\n' "$logs" | wc -l | tr -d ' ') lines)"
fi
if printf '%s\n' "$logs" | grep -q 'Ready'; then ok "the log of $SERVER_1 says Ready"; else fail "the log of $SERVER_1 does not say Ready"; fi
# The command of the next check must work at all: here it has to open a connection. Without
# this, a missing tool in a later image would look like "no connection opens".
if docker exec "$SERVER_1" timeout 5 bash -c "exec 3<>/dev/tcp/127.0.0.1/8000" >/dev/null 2>&1; then
    can_connect=1
    ok "from inside $SERVER_1 the connection test opens a connection to the server itself (127.0.0.1/8000)"
else
    can_connect=0
    fail "from inside $SERVER_1 the connection test cannot open a connection to 127.0.0.1/8000: the test does not work in this image, so the next two lines show nothing"
fi
for target in 1.1.1.1/443 example.com/443; do
    if docker exec "$SERVER_1" timeout 5 bash -c "exec 3<>/dev/tcp/$target" >/dev/null 2>&1; then
        fail "from inside $SERVER_1 a connection opens to $target"
    elif [ "$can_connect" = "1" ]; then
        ok "from inside $SERVER_1 no connection opens to $target"
    else
        fail "from inside $SERVER_1: not known whether a connection opens to $target"
    fi
done
start_server "$SERVER_3" none
if wait_healthy "$SERVER_3"; then
    ok "a server with no network at all (--network none) gets healthy too"
else
    fail "a server with no network at all did not get healthy"
    docker logs "$SERVER_3" 2>&1 | tail -n 8 | sed 's/^/        /'
fi
docker rm -f "$SERVER_3" >/dev/null 2>&1

# ---------------------------------------------------------------------------------------
title "3 the volume is read-only for the server"

mounts=$(docker inspect --format '{{range .Mounts}}{{.Type}} {{.Name}} {{.Destination}} rw={{.RW}};{{end}}' "$SERVER_1")
if [ "$mounts" = "volume $MODELS_VOLUME /models rw=false;" ]; then
    ok "the only mount of $SERVER_1: $mounts"
else
    fail "the mounts of $SERVER_1: $mounts (expected: volume $MODELS_VOLUME /models rw=false;)"
fi
# refused_write <what> <shell command> : the command must fail inside the server, and for
# this reason: "Read-only file system". Any other failure (no bash, no such container) says
# nothing about the volume and fails the line.
refused_write() {
    if answer=$(docker exec "$SERVER_1" bash -c "$2" 2>&1); then
        fail "the server could do it: $1"
    elif printf '%s\n' "$answer" | grep -q 'Read-only file system'; then
        ok "$1 fails inside the server: Read-only file system"
    else
        fail "$1: the test itself failed, not the write: $answer"
    fi
}
refused_write "writing a file into the model folder" "echo x > $MODEL_FOLDER/written-by-the-server"
refused_write "changing config.json" "echo x >> $MODEL_FOLDER/config.json"

# ---------------------------------------------------------------------------------------
title "4 the checks of run_checks.py"

docker run --name "$RUNNER" --network "$NETWORK" --read-only --cap-drop ALL \
    --security-opt no-new-privileges:true --memory 128m \
    -e "EMBEDDING_URL=http://$SERVER_1:8000" -e "EMBEDDING_URL_2=http://$SERVER_2:8000" \
    "$CHECKS_IMAGE" >/dev/null 2>&1
code=$(docker inspect --format '{{.State.ExitCode}}' "$RUNNER")
output=$(docker logs "$RUNNER" 2>&1)
printf '%s\n' "$output" | grep -E '^(ok|FAIL|note) ' | sed 's/^/        /'
if [ "$code" = "0" ]; then
    ok "run_checks.py: $(printf '%s\n' "$output" | grep -c '^ok ') lines hold"
else
    fail "run_checks.py ended with code $code: $(printf '%s\n' "$output" | grep -c '^FAIL ') lines failed"
fi

# ---------------------------------------------------------------------------------------
title "5 after the checks"

for server in "$SERVER_1" "$SERVER_2"; do
    state=$(docker inspect --format 'running={{.State.Running}} restarts={{.RestartCount}} out_of_memory={{.State.OOMKilled}}' "$server")
    if [ "$state" = "running=true restarts=0 out_of_memory=false" ]; then
        ok "$server still runs, was not restarted and not stopped for lack of memory"
    else
        fail "$server: $state"
    fi
    note "$server memory in use / limit: $(docker stats --no-stream --format '{{.MemUsage}}' "$server")"
done
if [ "$(volume_listing)" = "$before" ]; then
    ok "no file of the volume changed (same names, sizes and times of last change: $(printf '%s\n' "$before" | wc -l | tr -d ' ') files)"
else
    fail "files of the volume changed"
fi

printf '\n'
if [ "$failed" -eq 0 ]; then
    printf 'embedding checks: all hold\n'
    exit 0
fi
printf 'embedding checks: %s FAILED\n' "$failed"
exit 1
