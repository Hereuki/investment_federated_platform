#!/bin/sh
# model-fetch against the real model site. Needs Docker, a POSIX shell (Linux, macOS, Git
# Bash, WSL), the internet, and about 3 GB of free disk for Docker. It downloads 2.6 GB once
# and about 0.6 GB a second time (part 5).
#
#   sh services/model-fetch/checks/real.sh
#
# The platform does not have to run, and nothing of the platform is touched: the script
# builds its own images and makes its own volume and network. Every name it makes starts
# with PREFIX (default "mfcheck-"). At the end it removes what it made in this run. The volume
# <PREFIX>models is made by part 3 only: a run without part 3 uses the one an earlier run
# kept, and never removes it.
#
#   1  no internet     an empty volume and no network: exit code 1 and the plain message
#   2  wrong checksum  a copy of the pins with one changed SHA-256: exit code 2, the file is
#                      not installed, no ".part" file and no ".complete" are left
#   3  first run       all 9 pinned files arrive; the time is measured; every file is read
#                      again and compared with the pins (JMF-08)
#   4  second run      with no network at all: exit code 0 in seconds, "already_complete",
#                      no file changed (JMF-04)
#   5  interrupted     the large file is cut back to a ".part" file, the job is started and
#                      killed in the middle, then started again: it continues the file
#                      (HTTP Range) and the checksum is right
#
# Settings (environment variables):
#   PREFIX        start of every name this script makes. Default: mfcheck-
#   PARTS         which parts to run. Default: "1 2 3 4 5". Parts 4 and 5 need the volume
#                 that part 3 fills: run them with part 3, or after a run with part 3 and
#                 KEEP_VOLUME=1. "1 2" needs no large download.
#   KEEP_VOLUME   1 keeps the volume <PREFIX>models that part 3 of this run made
#                 (tests/embedding/check.sh can use it). Default: 0. A volume this run did
#                 not make is kept whatever this says; part 5 changes its content and puts
#                 it right again.
#   KEEP_IMAGES   1 keeps the two images this script builds. Default: 0
#   CUT_MB        part 5: how much of the large file is fetched again. Default: 600
#
# Exit code 0 when every check holds, 1 otherwise.

set -u

cd "$(dirname "$0")/../../.." || exit 1

# Git Bash would turn "/models" in an argument into a Windows path.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

PREFIX=${PREFIX:-mfcheck-}
PARTS=${PARTS:-1 2 3 4 5}
KEEP_VOLUME=${KEEP_VOLUME:-0}
KEEP_IMAGES=${KEEP_IMAGES:-0}
CUT_MB=${CUT_MB:-600}

BASE_IMAGE=${PREFIX}python-base
IMAGE=${PREFIX}model-fetch
BAD_IMAGE=${PREFIX}model-fetch-badpins
VOLUME=${PREFIX}models
FAIL_VOLUME=${PREFIX}models-fail
NETWORK=${PREFIX}fetch-egress
JOB=${PREFIX}model-fetch-run
LLM=llm/Qwen3-4B-Q4_K_M.gguf
STATE_SCRIPT=services/model-fetch/checks/volume_state.py

failed=0
made_volume=0 # 1 once part 3 of this run has made $VOLUME; only then is it ours to remove
ok() { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; failed=$((failed + 1)); }
note() { printf '      %s\n' "$1"; }
title() { printf '\n== %s\n' "$1"; }
wants() { case " $PARTS " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

cleanup() {
    docker rm -f "$JOB" >/dev/null 2>&1
    docker volume rm "$FAIL_VOLUME" >/dev/null 2>&1
    docker network rm "$NETWORK" >/dev/null 2>&1
    docker image rm "$BAD_IMAGE" >/dev/null 2>&1
    [ "$KEEP_VOLUME" = "1" ] || [ "$made_volume" != "1" ] || docker volume rm "$VOLUME" >/dev/null 2>&1
    [ "$KEEP_IMAGES" = "1" ] || docker image rm "$IMAGE" "$BASE_IMAGE" >/dev/null 2>&1
}
trap cleanup EXIT
trap 'exit 1' INT TERM

# A new volume belongs to root. In the platform the job volumes-init makes these folders and
# gives them to the user of the services (uid 10001). Here one command does the same.
prepare_volume() {
    docker volume create "$1" >/dev/null || return 1
    docker run --rm --network none --user 0:0 --read-only --cap-drop ALL \
        --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER \
        --mount "type=volume,source=$1,target=/models" "$IMAGE" \
        python -c "import os
for folder in ('/models', '/models/llm', '/models/embedding'):
    os.makedirs(folder, exist_ok=True)
    os.chown(folder, 10001, 10001)
    os.chmod(folder, 0o755)"
}

# job <volume> <image> <network option> [show]
# Runs the job as the Compose files of the platform run it. With "show" its log lines are
# printed while it runs. The exit code of the job is left in $code, its output in $logs.
job() {
    docker rm -f "$JOB" >/dev/null 2>&1
    # shellcheck disable=SC2086
    docker create --name "$JOB" \
        --user 10001:10001 --read-only --tmpfs /tmp --init --cap-drop ALL \
        --security-opt no-new-privileges:true --memory 256m --restart no \
        -e IFP_CELL=global -e IFP_REGION=GLOBAL -e IFP_SERVICE=model-fetch -e IFP_LOG_LEVEL=info \
        -e MODEL_LLM_REPO=Qwen/Qwen3-4B-GGUF -e MODEL_LLM_FILE=Qwen3-4B-Q4_K_M.gguf \
        -e MODEL_LLM_TARGET=/models/llm/Qwen3-4B-Q4_K_M.gguf \
        -e MODEL_EMBED_REPO=BAAI/bge-small-en-v1.5 \
        -e MODEL_EMBED_TARGET=/models/embedding/bge-small-en-v1.5 \
        -e MODEL_FETCH_BASE_URL=https://huggingface.co \
        --mount "type=volume,source=$1,target=/models" $3 "$2" >/dev/null || return 1
    if [ "${4:-}" = "show" ]; then
        docker start -a "$JOB" 2>&1 | sed 's/^/        /'
    else
        docker start -a "$JOB" >/dev/null 2>&1
    fi
    code=$(docker inspect --format '{{.State.ExitCode}}' "$JOB")
    logs=$(docker logs "$JOB" 2>&1)
}

# state <volume> list|verify : what is in the volume, read by a container with no network
# that mounts the volume read-only.
state() {
    docker run --rm -i --network none --user 10001:10001 --read-only \
        --mount "type=volume,source=$1,target=/models,readonly" "$IMAGE" python - "$2" <"$STATE_SCRIPT"
}

has_line() { printf '%s\n' "$1" | grep -q -- "$2"; }
count_lines() { printf '%s\n' "$1" | grep -c -- "$2"; }

# ---------------------------------------------------------------------------------------
title "0 build the images"

if docker build -q -f deploy/images/python-base/Dockerfile -t "$BASE_IMAGE" . >/dev/null \
    && docker build -q -f services/model-fetch/Dockerfile \
        --build-context "ifp/python-base=docker-image://$BASE_IMAGE" -t "$IMAGE" . >/dev/null; then
    ok "built $BASE_IMAGE and $IMAGE"
else
    fail "the images could not be built"
    exit 1
fi
pinned_bytes=$(docker run --rm --network none "$IMAGE" python -c "import json
print(sum(f['bytes'] for m in json.load(open('/app/pins.json'))['models'] for f in m['files']))")
llm_bytes=$(docker run --rm --network none "$IMAGE" python -c "import json
print([f['bytes'] for m in json.load(open('/app/pins.json'))['models'] for f in m['files'] if f['path'].endswith('.gguf')][0])")
note "the pins name $pinned_bytes bytes in all; the large file has $llm_bytes bytes"

if wants 3 && docker volume inspect "$VOLUME" >/dev/null 2>&1; then
    fail "the volume $VOLUME exists already, so part 3 would not be a first run. Remove it: docker volume rm $VOLUME"
    exit 1
fi
# Docker makes a volume that is named in --mount and does not exist. Parts 4 and 5 must not
# make an empty one that way.
if ! wants 3 && { wants 4 || wants 5; } && ! docker volume inspect "$VOLUME" >/dev/null 2>&1; then
    fail "parts 4 and 5 need the volume $VOLUME that part 3 fills. Run part 3 too, or run part 3 first with KEEP_VOLUME=1."
    exit 1
fi
docker network create "$NETWORK" >/dev/null 2>&1 || true

# ---------------------------------------------------------------------------------------
if wants 1; then
    title "1 no internet, empty volume"
    docker volume rm "$FAIL_VOLUME" >/dev/null 2>&1
    prepare_volume "$FAIL_VOLUME"
    job "$FAIL_VOLUME" "$IMAGE" "--network none"
    if [ "$code" = "1" ]; then ok "exit code 1"; else fail "exit code $code, expected 1"; fi
    message=$(printf '%s\n' "$logs" | grep '^model-fetch: ')
    case "$message" in
        "model-fetch: could not download "*" from huggingface.co. Check the internet connection or the proxy settings, then run \`docker compose up\` again; finished files are kept.")
            ok "message: $message" ;;
        *) fail "message: '$message'" ;;
    esac
    left=$(state "$FAIL_VOLUME" list)
    if [ -z "$left" ]; then ok "the volume holds no file"; else
        fail "the volume holds files:"; printf '%s\n' "$left" | sed 's/^/        /'; fi
fi

# ---------------------------------------------------------------------------------------
if wants 2; then
    title "2 wrong checksum in a copy of the pins"
    docker volume rm "$FAIL_VOLUME" >/dev/null 2>&1
    prepare_volume "$FAIL_VOLUME"
    # The same image with one changed line in pins.json: the SHA-256 of config.json (743 bytes).
    if docker build -q -t "$BAD_IMAGE" - >/dev/null <<EOF
FROM $IMAGE
USER root
RUN python -c "import json; p = '/app/pins.json'; d = json.load(open(p)); f = [x for m in d['models'] for x in m['files'] if x['path'] == 'config.json'][0]; f['sha256'] = '0' * 64; json.dump(d, open(p, 'w'), indent=2)"
USER 10001:10001
EOF
    then
        job "$FAIL_VOLUME" "$BAD_IMAGE" "--network $NETWORK"
        if [ "$code" = "2" ]; then ok "exit code 2"; else fail "exit code $code, expected 2"; fi
        message=$(printf '%s\n' "$logs" | grep '^model-fetch: ')
        if [ "$message" = "model-fetch: config.json does not match its pinned checksum. Nothing was installed." ]; then
            ok "message: $message"
        else
            fail "message: '$message'"
        fi
        left=$(state "$FAIL_VOLUME" list)
        if has_line "$left" '^embedding/bge-small-en-v1\.5/config\.json '; then
            fail "config.json is in the volume although its checksum did not match"
        else
            ok "config.json is not in the volume"
        fi
        if has_line "$left" '\.part ' || has_line "$left" '^\.complete ' || has_line "$left" '^checksums\.json '; then
            fail "a .part file, .complete or checksums.json was left:"
            printf '%s\n' "$left" | sed 's/^/        /'
        else
            ok "no .part file, no .complete, no checksums.json ($(count_lines "$left" .) smaller files that matched are kept)"
        fi
    else
        fail "the image with the changed pins could not be built"
    fi
    docker volume rm "$FAIL_VOLUME" >/dev/null 2>&1
fi

# ---------------------------------------------------------------------------------------
if wants 3; then
    title "3 first run: the real download"
    made_volume=1 # it did not exist before (checked above)
    prepare_volume "$VOLUME"
    started=$(date +%s)
    job "$VOLUME" "$IMAGE" "--network $NETWORK" show
    seconds=$(($(date +%s) - started))
    if [ "$code" = "0" ]; then ok "exit code 0 after $seconds seconds"; else fail "exit code $code after $seconds seconds"; fi
    if has_line "$logs" '"event": "download_done".*"downloaded": 9'; then
        ok "the job says it downloaded 9 files"
    else
        fail "no line download_done with downloaded: 9"
    fi
    if has_line "$logs" '"model_pinned".*"repo": "Qwen/Qwen3-4B-GGUF".*"licence": "Apache-2.0"' \
        && has_line "$logs" '"model_pinned".*"repo": "BAAI/bge-small-en-v1.5".*"licence": "MIT"'; then
        ok "the job printed both models with revision and licence:"
        printf '%s\n' "$logs" | grep '"model_pinned"' | sed 's/.*"detail": /        /; s/}$//'
    else
        fail "the job did not print both models with their licences"
    fi
    if verified=$(state "$VOLUME" verify); then
        ok "read again and compared with the pins: $(printf '%s\n' "$verified" | tail -n 1)"
    else
        fail "the files in the volume are not the pinned ones:"
        printf '%s\n' "$verified" | grep -v '^same' | sed 's/^/        /'
    fi
    if [ "$(printf '%s\n' "$verified" | tail -n 1)" = "verified 9 files $pinned_bytes bytes" ]; then
        ok "9 files, $pinned_bytes bytes: what the pins name"
    else
        fail "expected: verified 9 files $pinned_bytes bytes"
    fi
    listed=$(state "$VOLUME" list)
    if has_line "$listed" '^\.complete ' && has_line "$listed" '^checksums\.json ' && ! has_line "$listed" '\.part '; then
        ok ".complete and checksums.json are there, no .part file is left"
    else
        fail ".complete or checksums.json is missing, or a .part file is left"
    fi
    note "measured: $pinned_bytes bytes in $seconds seconds (this depends on the internet line)"
fi

# ---------------------------------------------------------------------------------------
if wants 4; then
    title "4 second run, with no network"
    before=$(state "$VOLUME" list)
    started=$(date +%s)
    job "$VOLUME" "$IMAGE" "--network none"
    seconds=$(($(date +%s) - started))
    if [ "$code" = "0" ]; then ok "exit code 0 after $seconds seconds, with no network"; else fail "exit code $code"; fi
    # The time includes creating and starting the container, which is slow on a busy machine.
    if [ "$seconds" -le 60 ]; then ok "it took $seconds seconds (60 or fewer)"; else fail "it took $seconds seconds"; fi
    if [ "$(printf '%s\n' "$logs" | tail -n 1 | grep -c '"event": "already_complete"')" = "1" ]; then
        ok "the last log line is already_complete"
    else
        fail "the last log line is not already_complete"
    fi
    if has_line "$logs" '"download_started"' || has_line "$logs" '"file_downloaded"'; then
        fail "the job started a download"
    else
        ok "no download was started"
    fi
    if [ "$(state "$VOLUME" list)" = "$before" ]; then
        ok "no file changed (same names, sizes and times of last change: $(count_lines "$before" .) files)"
    else
        fail "files changed"
    fi
fi

# ---------------------------------------------------------------------------------------
if wants 5; then
    title "5 interrupted download of the large file"
    # Make the state a broken download leaves: a ".part" file that is the start of the file.
    cut=$(docker run --rm --network none --user 10001:10001 --read-only \
        --mount "type=volume,source=$VOLUME,target=/models" "$IMAGE" python -c "import os
path = '/models/$LLM'
keep = os.path.getsize(path) - $CUT_MB * 1000 * 1000
os.truncate(path, keep)
os.rename(path, path + '.part')
os.unlink('/models/.complete')
print(keep)")
    note "the large file is now a .part file of $cut bytes; $CUT_MB MB are missing"

    # First try: start it, wait for the first progress line, kill it.
    docker rm -f "$JOB" >/dev/null 2>&1
    docker run -d --name "$JOB" \
        --user 10001:10001 --read-only --tmpfs /tmp --init --cap-drop ALL \
        --security-opt no-new-privileges:true --memory 256m \
        -e IFP_CELL=global -e IFP_REGION=GLOBAL -e IFP_SERVICE=model-fetch \
        --mount "type=volume,source=$VOLUME,target=/models" --network "$NETWORK" "$IMAGE" >/dev/null
    waited=0
    while [ "$waited" -lt 180 ]; do
        logs=$(docker logs "$JOB" 2>&1)
        if has_line "$logs" '"download_progress"'; then break; fi
        [ "$(docker inspect --format '{{.State.Running}}' "$JOB")" = "true" ] || break
        sleep 1
        waited=$((waited + 1))
    done
    if has_line "$logs" '"event": "download_continued".*"file": "Qwen3-4B-Q4_K_M.gguf"'; then
        ok "the model site agreed to send only the rest: $(printf '%s\n' "$logs" | grep '"download_continued"' | sed 's/.*"detail": //; s/}$//')"
    else
        fail "no line download_continued for the large file"
    fi
    if [ "$(docker inspect --format '{{.State.Running}}' "$JOB")" = "true" ]; then
        docker kill "$JOB" >/dev/null
        listed=$(state "$VOLUME" list)
        part=$(printf '%s\n' "$listed" | grep "^$LLM\.part " | cut -d' ' -f2)
        if [ -n "$part" ] && [ "$part" -gt "$cut" ] && [ "$part" -lt "$llm_bytes" ]; then
            ok "killed in the middle: the .part file has $part bytes (it grew by $((part - cut)))"
        else
            fail "after the kill the .part file has '${part}' bytes; expected more than $cut and fewer than $llm_bytes"
        fi
        if has_line "$listed" "^$LLM " || has_line "$listed" '^\.complete '; then
            fail "after the kill a file with the final name or .complete exists"
        else
            ok "after the kill: no file under the final name, no .complete"
        fi

        # Second try: it must finish the file.
        started=$(date +%s)
        job "$VOLUME" "$IMAGE" "--network $NETWORK" show
        seconds=$(($(date +%s) - started))
        if [ "$code" = "0" ]; then ok "started again: exit code 0 after $seconds seconds"; else fail "started again: exit code $code"; fi
        if has_line "$logs" '"event": "download_continued".*"file": "Qwen3-4B-Q4_K_M.gguf"'; then
            ok "it continued the file: $(printf '%s\n' "$logs" | grep '"download_continued"' | sed 's/.*"detail": //; s/}$//')"
        else
            fail "the second try did not continue the file"
        fi
        if has_line "$logs" '"event": "download_done".*"kept": 8, "downloaded": 1'; then
            ok "8 files kept, 1 downloaded"
        else
            fail "expected download_done with kept: 8, downloaded: 1"
        fi
    else
        code=$(docker inspect --format '{{.State.ExitCode}}' "$JOB")
        if [ "$code" = "0" ]; then
            note "the download ended before it could be killed (a fast line). Set CUT_MB higher to see the kill."
        else
            fail "the job ended with code $code before it could be killed"
            docker logs "$JOB" 2>&1 | tail -n 5 | sed 's/^/        /'
        fi
    fi
    if verified=$(state "$VOLUME" verify); then
        ok "read again and compared with the pins: $(printf '%s\n' "$verified" | tail -n 1)"
    else
        fail "the files in the volume are not the pinned ones:"
        printf '%s\n' "$verified" | grep -v '^same' | sed 's/^/        /'
    fi
    listed=$(state "$VOLUME" list)
    if has_line "$listed" '^\.complete ' && ! has_line "$listed" '\.part '; then
        ok ".complete is there again, no .part file is left"
    else
        fail ".complete is missing or a .part file is left"
    fi
fi

printf '\n'
if { [ "$KEEP_VOLUME" = "1" ] || [ "$made_volume" != "1" ]; } && docker volume inspect "$VOLUME" >/dev/null 2>&1; then
    printf 'the volume %s is kept. Remove it with: docker volume rm %s\n' "$VOLUME" "$VOLUME"
fi
if [ "$failed" -eq 0 ]; then
    printf 'model-fetch checks: all hold\n'
    exit 0
fi
printf 'model-fetch checks: %s FAILED\n' "$failed"
exit 1
