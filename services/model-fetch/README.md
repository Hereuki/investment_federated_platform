# model-fetch

The image `ifp/model-fetch`. A job: it runs once at the start and exits. It is the only
container that reaches the internet during a start. Contract: `docs/contracts/api/jobs.md`,
section 4.

## What it does

It downloads the two models into the volume `models`, once:

| What | From | To |
|---|---|---|
| The language model, one file of 2.5 GB, licence Apache-2.0 | `Qwen/Qwen3-4B-GGUF`, file `Qwen3-4B-Q4_K_M.gguf` | `/models/llm/Qwen3-4B-Q4_K_M.gguf` |
| The embedding model, 8 files, 134 MB together, licence MIT | `BAAI/bge-small-en-v1.5` | `/models/embedding/bge-small-en-v1.5/` |

Then it writes `/models/checksums.json` (every file with its repository, commit, size and
SHA-256) and, last, `/models/.complete`. On a later start it sees `.complete` and does
nothing; that start needs no internet.

No API key and no account is needed. Both model repositories are public.

### Pinned files only

`pins.json` lists every file this job may download. Each is pinned three ways: the
commit of the model repository (never a branch such as `main`), the size in bytes, and the
SHA-256 of the bytes. The address of a file is
`<MODEL_FETCH_BASE_URL>/<repo>/resolve/<commit>/<file>`.

A model or file that is not in `pins.json` is refused before any request is made.

### Licences

Every model in `pins.json` also names its licence (`"licence": "Apache-2.0"`). A model
without one is refused, and so the image does not build. The job prints one log line per
pinned model at every start, before anything else:

```
{"event": "model_pinned", "detail": {"repo": "Qwen/Qwen3-4B-GGUF", "revision": "bc640142c66e1fdd12af0bd68f40445458f3869b", "licence": "Apache-2.0", "files": 1, "megabytes": 2497}}
{"event": "model_pinned", "detail": {"repo": "BAAI/bge-small-en-v1.5", "revision": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a", "licence": "MIT", "files": 8, "megabytes": 134}}
```

(Shortened: a real line also has `time`, `service`, `cell`, `level` and `ids`.)

`THIRD-PARTY-MODELS.md` in the repository root lists the models, their sizes and licences,
and says how each licence was checked. A unit test fails when that page and `pins.json`
disagree.

The field `licence` is not in the contract (`docs/contracts/api/jobs.md`, section 4, shows
`pins.json` without it). `checksums.json` in the volume is as the contract says and has no
licence field.

### Download hosts

A request goes only to these hosts:

- the host of `MODEL_FETCH_BASE_URL` (`huggingface.co`);
- a name that ends with `.huggingface.co` or `.hf.co`. The model site answers the request
  for a large file with a redirect to one of its own file hosts (`us.aws.cdn.hf.co` on
  2026-12-22).

A redirect to any other host is not followed: no connection to that host is opened, the job
ends with code 1 and names the host. A redirect from `https` to an address without `https`
is refused too. The list is `DOWNLOAD_HOSTS` in `app/fetch.py`. What is installed never
depends on the host: every file must have its pinned size and SHA-256.

### How a file is fetched

1. It is written to `<name>.part`.
2. If the download breaks, it continues where it stopped (HTTP `Range`), also after the
   job was stopped and started again. If the server cannot do that, the file is fetched again
   from the start.
3. When the size is right, the SHA-256 of the whole file is checked.
4. Only then is it written to the disk (`fsync`) and renamed to its final name, and the
   rename is written to the disk too. A file with a final name is always complete and
   checked, also after a crash of the machine. `.complete` is written the same way, last.

A wrong checksum or a wrong size counts as a failed try: the downloaded file is deleted and
the file is fetched again, up to `MODEL_FETCH_RETRIES` tries. If it is still wrong, nothing
is put in place and the job ends with code 2 and this line:
`<file> does not match its pinned checksum. Nothing was installed.`

### What is checked on a later start

- `.complete` is there and holds the SHA-256 of this image's `pins.json`: nothing to do. No
  file is read again and no network is used.
- Otherwise `.complete` is removed first. Every file is then checked by size and SHA-256.
  Right files are kept. Missing or damaged files are fetched again.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION` | text | `global`, `GLOBAL`. | `global`, `GLOBAL` |
| `IFP_SERVICE` | text | This image accepts only `model-fetch`. | `model-fetch` |
| `MODEL_FETCH_RETRIES` | whole number, optional | Tries per file. Default 5. | not set |
| `MODEL_FETCH_TIMEOUT_SECONDS` | whole number, optional | Longest wait for the server, per request. Default 60. | not set |
| `MODEL_LLM_REPO` | text | The language model repository. Must be pinned. | `Qwen/Qwen3-4B-GGUF` |
| `MODEL_LLM_FILE` | text | The one file wanted from it. Must be pinned. | `Qwen3-4B-Q4_K_M.gguf` |
| `MODEL_LLM_TARGET` | text | The full path the file gets. Must be inside `/models`. | `/models/llm/Qwen3-4B-Q4_K_M.gguf` |
| `MODEL_EMBED_REPO` | text | The embedding model repository. Every pinned file of it is fetched. | `BAAI/bge-small-en-v1.5` |
| `MODEL_EMBED_TARGET` | text | The folder its files get. Must be inside `/models`. | `/models/embedding/bge-small-en-v1.5` |
| `MODEL_FETCH_BASE_URL` | text | Where the repositories are served. An `http` or `https` address without user name or query. | `https://huggingface.co` |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. User 10001, read-only root file system. Volume: `models` at
`/models`, writable, prepared by `volumes-init`. Network: it needs to reach the model site
on port 443 on the first start. It uses the standard library only.

The six `MODEL_*` settings of the table are optional too: their defaults are the values of
the topology.

Log events: `model_pinned` (one per pinned model: repository, commit, licence),
`already_complete`, `download_started`, `download_progress` (file and percent, about every
10 seconds while a large file comes in), `download_continued` (file and percent: the model
site agreed to send only the rest of a partial file), `file_downloaded`, `file_kept`,
`download_done`.
Every request carries the user agent `ifp-model-fetch` and no token or cookie.

It tries a failing request `MODEL_FETCH_RETRIES` times, waiting 1, 2, 4, 8 ... seconds in
between (at most 30). A try that made the partial file longer than it ever was before it
broke does not count. Bytes alone are not enough: when a server ignores `Range` and breaks
every answer at the same place, the file does not grow, the tries count, and the job ends
with code 1 after `MODEL_FETCH_RETRIES` of them. An answer that says the file is not there
(HTTP 4xx) ends the job at once. Before a download it checks that the volume can be written
and has room for what is still missing.

## Exit codes

| Code | When | Message on stderr |
|---|---|---|
| 0 | The models are in place (downloaded now, or already complete). | |
| 1 | A file could not be downloaded. Also: a setting is missing or wrong, or names a model that is not pinned; a redirect to a host that is not a download host. | ``could not download <file> from <host>. Check the internet connection or the proxy settings, then run `docker compose up` again; finished files are kept.`` |
| 2 | A file did not match its pinned checksum or size. | `<file> does not match its pinned checksum. Nothing was installed.` |
| 3 | The volume is not mounted, cannot be written or has too little free space. Checked before the download. | a plain line that names the folder and the space needed |

After a code other than 0 the start stops, because the model servers wait for this job. Fix
the cause and start again: what was already downloaded is kept.

## Changing a model

`pins.json` is written by a tool, not by hand. It reads the commit, the sizes and the
SHA-256 values from the model site and prints the new file:

```
docker compose -f tools/compose.tools.yaml build pin-models
docker compose -f tools/compose.tools.yaml run --rm -T pin-models > pins.new.json
```

Review `pins.new.json`, then move it over `services/model-fetch/pins.json`. Add
`--keep-revisions` after `pin-models` to keep the pinned commits and only read sizes and
checksums again. Rebuild the image and run its test stage. On the next start the changed
pins are seen (`.complete` no longer matches) and the missing files are fetched.

The licence is written by a person: `"licence"` in `pins.json`, after reading the model
page. The tool keeps it. It also reads the licence the model site states for the repository
at the commit and stops when that is not the one in `pins.json`. For a new model, write the
repository, the file list and the licence into `pins.json` first, then run the tool. After
a change, bring `THIRD-PARTY-MODELS.md` up to date; the test stage fails until it agrees.

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/model-fetch/Dockerfile -t ifp/model-fetch .
docker build -f services/model-fetch/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` against a small model server on
`127.0.0.1` inside the build. The tests use no internet. The cases are in `TESTPLAN.md`.

### Checks against the real model site

```
sh services/model-fetch/checks/real.sh
```

Needs Docker, a POSIX shell (Linux, macOS, Git Bash, WSL), the internet and about 3 GB of
disk for Docker. The platform does not have to run and is not touched: the script builds its
own images and uses its own volume and network, all named `mfcheck-...` (`PREFIX` changes
that), and removes at the end what it made in this run. It runs the job as the Compose files
run it (user 10001, read-only root, no capabilities, 256 MiB).

| Part | What it shows |
|---|---|
| 1 no internet | empty volume, `--network none`: exit code 1, the plain message, no file left |
| 2 wrong checksum | an image with one changed SHA-256 in its `pins.json`: exit code 2, the message, the file is not installed, no `.part`, no `.complete` |
| 3 first run | all 9 files arrive from the real site; the time is printed; every file is read again by other code and compared with the pins |
| 4 second run | with `--network none`: exit code 0, `already_complete`, no file changed |
| 5 interrupted | the large file is cut back to a `.part` file; the job is started, killed in the middle and started again: it continues the file with a `Range` request and the checksum is right |

`PARTS="1 2"` runs only the first two parts (no large download). `KEEP_VOLUME=1` keeps the
volume `mfcheck-models`, for `tests/embedding/check.sh`. Only part 3 makes that volume, and
only a run that made it removes it: a later run of other parts (`PARTS="4 5"`) uses the kept
volume and leaves it there; remove it with `docker volume rm mfcheck-models`. Part 5
downloads `CUT_MB` (600) MB a second time. The header of the script lists every setting.

Without a POSIX shell, parts 3 and 4 are what the platform itself does: start it twice and
read `docker compose logs model-fetch` (`TESTPLAN.md`, cases 40 and 41).

## Measured

On one machine and one internet line. Docker Desktop on Windows 11, 12 processors.

- Test stage: 80 tests pass.
- `checks/real.sh`, all five parts: every line held. While it ran, another full copy of the
  platform was running on the same machine (load average about 40 on 12 processors). This
  was before the last change to the download code (what counts as progress; `fsync` before
  the rename). After that change parts 1 and 2 were run again and held, and part 3 was
  started and stopped after 52 seconds: the 8 files of the embedding model (134 038 167
  bytes) were in the volume and equal to the pins. The full parts 3 to 5 were not run
  again*.
  - First run: 9 files, 2 631 318 423 bytes, in 686 seconds (11 minutes 26 seconds; about
    3.8 MB a second). The model site sent the two large files on to `us.aws.cdn.hf.co`.
  - Second run with no network: exit code 0 after 13 seconds, and after 5 seconds in a
    later run when the machine was less busy (the time includes creating and starting the
    container), `already_complete`, 11 files unchanged.
  - No network on an empty volume: exit code 1 after five tries (they take 15 seconds).
  - Interrupted: killed at 77 percent of the large file; the `.part` file had grown by
    41 MB and was kept; the next start continued at 77 percent and ended with code 0 after
    157 seconds; all 9 files matched the pins.
- In an earlier full start of the platform (before the licence field) the job took 6 minutes
  23 seconds for the same files. The time depends on the line and on the load.
- The pinned embedding server started on the 8 embedding files with no network
  (`tests/embedding/`). The pinned language model server loaded the large file in an earlier
  full start; not repeated with this build*.
- The pin tool, run with `--keep-revisions`, printed a file equal to `pins.json`.
- Behind a web proxy: not tried*.

\* Not measured with this build.
