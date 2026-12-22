# embedding checks

Checks of the real embedding server: the third-party image
`ghcr.io/huggingface/text-embeddings-inference:cpu-1.10` with the model
`BAAI/bge-small-en-v1.5`, as `embedding-<cell>` runs it. Contract:
`docs/contracts/api/embedding.md`. Full plan: `docs/test-plans/embedding-model.md`; the cases
EMB-01 to EMB-05 are here (`TESTPLAN.md`).

The server has no code in this repository. These checks say what the image really does.
Figures marked with * were not measured.

## What is here

| File | What |
|---|---|
| `run_checks.py` | The checks. Talks to a running server over HTTP. Standard library only. |
| `Dockerfile` | The image of the checks: `python:3.13-slim` and `run_checks.py`. No package is installed. |
| `compose.yaml` | Two servers and the checks, in one small Compose project of its own. Any shell. |
| `check.sh` | The same, with `docker run`, and more: no download, no write to the volume, a start with no network. POSIX shell. |

Nothing here is part of `docker compose up` in the repository root. No port is published, no
folder is mounted, and the Docker socket is not used.

## What you need

Docker, and a volume that `model-fetch` has filled:

- the volume of the platform, `ifp_models`. It exists after the platform was started once.
  The platform does not have to run. This is the default.
- or the volume that `services/model-fetch/checks/real.sh` keeps with `KEEP_VOLUME=1`
  (`mfcheck-models`). Name it in `MODELS_VOLUME`.

The volume is mounted read-only and is never changed or removed. No internet is needed: the
network of the servers has no route out.

## Run

In the repository root.

Any shell (also PowerShell):

```
docker compose -f tests/embedding/compose.yaml up --build --abort-on-container-exit --exit-code-from checks
docker compose -f tests/embedding/compose.yaml down
```

The first command prints one line per check and ends with the exit code of the checks. The
servers in it have the health check of the platform; the checks start only when both servers
are healthy.

POSIX shell (Linux, macOS, Git Bash, WSL):

```
sh tests/embedding/check.sh
```

With another volume, in a POSIX shell:

```
MODELS_VOLUME=mfcheck-models sh tests/embedding/check.sh
```

In PowerShell set the variable first: `$env:MODELS_VOLUME = "mfcheck-models"`.

`check.sh` names everything it makes `embcheck-...` (`PREFIX` changes that) and removes it at
the end. It ends with `embedding checks: all hold` and exit code 0, or with the number of
failed lines and exit code 1. It took 35 seconds here.

| Part of `check.sh` | What it shows |
|---|---|
| 1 start | two servers, started as the platform starts `embedding-<cell>`, on a network with no route out; the health check of the platform passes in both |
| 2 no download | the log of the server names no download; from inside the server no connection opens to the internet, while the same command does open one to the server itself; a third server with `--network none` gets healthy too |
| 3 read-only | the only mount is the volume, read-only; writing a file and changing `config.json` fail inside the server with `Read-only file system` |
| 4 checks | `run_checks.py` against both servers |
| 5 after | both servers still run, were not restarted, were not stopped for lack of memory; no file of the volume changed |

## Settings of `run_checks.py`

| Variable | Default | Meaning |
|---|---|---|
| `EMBEDDING_URL` | `http://embedding:8000` | the server |
| `EMBEDDING_URL_2` | empty | a second server on the same files; the same text must give the same vector |
| `WAIT_SECONDS` | `300` | how long to wait for `GET /health` to answer 200 |
| `EXPECT_NO_ROUTE_OUT` | `1` | the container of the checks must not reach the internet (it shares the network of the server). `0` skips this |

Output: one line per check, `ok    ...` or `FAIL  ...`. A line `note  ...` states a call
that took longer than the 10 seconds callers wait; it fails nothing. No text and no vector
is printed.

## What the image really does (measured)

Image `cpu-1.10` (it reports version 1.10.1), on Docker Desktop, Windows 11, 12 processors.

### Start and network

| Tried | Result |
|---|---|
| Start as the platform starts it, network with no route out | healthy 3 to 4 seconds after the start; about 15 seconds while the machine was busy with other work |
| The log of such a start | 10 lines, none about a download; `Ready` |
| Start with `--network none` and `HF_HUB_OFFLINE=1` | healthy |
| Start with `--network none` and without `HF_HUB_OFFLINE` | healthy too: with the model folder in place the image asks for nothing |
| Start on an **empty** volume with `HF_HUB_OFFLINE=1`, network with no route out | the image **tries to download** (`Downloading config.json` from `huggingface.co`), fails on the name lookup and exits with code 1 |
| The same on a network **with** a route out | requests reach `huggingface.co` and are answered 404; exit code 1 |
| `/info` | `max_input_length` 512, `max_client_batch_size` 32, `auto_truncate` true, `max_batch_requests` 8 |
| Tools in the image | `bash`, `timeout` and `curl` are there; `wget` is not |
| User | the image runs as root (uid 0) |
| Start as user 10001, read-only root, `/tmp` in memory, all capabilities dropped, `no-new-privileges` | healthy; all lines of `run_checks.py` hold |

So `HF_HUB_OFFLINE=1` does not keep this image from the internet. What keeps it is the
network without a route out, and the model folder being complete.

### Answers

| Request | Answer of the image | The contract says |
|---|---|---|
| one text | 200, one vector of 384 numbers, length 1 | the same |
| the same text twice; alone and in a batch of 32; on two servers | the same numbers, largest difference 0 | the same vector |
| 32 texts | 200, 32 vectors, in the order of the texts | the same |
| 33 texts | **422**, `error_type` `Validation` | 413 `Validation` |
| a text that is empty (`""`), alone or among others; `"inputs": []` | **400**, `error_type` `Empty` | 413 `Validation` |
| a text that is one blank | **200**, a vector | not stated (callers send non-empty texts) |
| a text over 512 tokens, `truncate` true | 200; cut at the end (two texts with the same start and different ends give the same vector) | the same |
| a text over 512 tokens, `truncate` false | **422**, `error_type` `Validation` | not stated |
| a text over 512 tokens, no `truncate` field | 200; cut (the image starts with `auto_truncate` on) | not stated |
| a body without `inputs` | 422, plain text, not the JSON error body | not stated |
| `GET /health` | 200, empty body | the same |

The status 413 was never seen. Callers act on "200 or not", so no caller has to change; the
table of `docs/contracts/api/embedding.md`, section 4.1, is not what the image does.
`run_checks.py` holds the measured answers in `MEASURED` and fails when the image answers
something else.

### Time and memory

Time of one call, measured from a container on the same network. No other container was
running (load average 7 to 9 on 12 processors; the server itself uses all processors):

| Call | Seconds |
|---|---|
| 1 short text | 0.04 to 0.09 |
| 32 short texts (3 to 22 words) | 0.4 to 1.0 |
| 32 texts of 200 words | 2.5 to 3.1 |
| 1 text at the limit of 512 tokens | 0.4 |
| 8 texts at the limit of 512 tokens | 3.1 |
| 32 texts at the limit of 512 tokens | 7.1 and 10.6 (two calls) |

While another full copy of the platform ran on the same machine (load average about 40),
the same calls took 4 to 7 seconds for 32 short texts and 77 to 83 seconds for 32 texts at
the limit. Callers wait 10 seconds for one call. A full batch of long texts can take longer
than that.

Memory of the server, limit 768 MiB: 324 to 334 MiB after the checks; 634 to 639 MiB after
batches of 32 long texts. It was not stopped for lack of memory. Without a limit it reached
679 MiB after the same batches.

## Not tested here

- EMB-06 to EMB-08 and EMB-10 to EMB-13 of the full plan. They need the builder, the query
  API, the ask service or the running platform. EMB-09 and EMB-14 are checked only in this
  throw-away set-up (`check.sh`), not on the networks of the platform.
- The answers 429 (overloaded), 500 and 503 of the contract. They were not provoked*.
- The same vectors on another machine or another processor type*.
- These checks inside the running platform: there the embedding network has only the three
  callers as members, and no check container is on it.
