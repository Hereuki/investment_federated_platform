# model-fetch

The image `ifp/model-fetch`. A job: it runs once at the start and exits. It is the only
container that reaches the internet during a start. Contract: `docs/contracts/api/jobs.md`,
section 4.

## What it does

It downloads the two models into the volume `models`, once:

| What | From | To |
|---|---|---|
| The language model, one file of 2.5 GB | `Qwen/Qwen3-4B-GGUF`, file `Qwen3-4B-Q4_K_M.gguf` | `/models/llm/Qwen3-4B-Q4_K_M.gguf` |
| The embedding model, 8 files, 134 MB together | `BAAI/bge-small-en-v1.5` | `/models/embedding/bge-small-en-v1.5/` |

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

### How a file is fetched

1. It is written to `<name>.part`.
2. If the download breaks, it continues where it stopped (HTTP `Range`), also after the
   job was stopped and started again. If the server cannot do that, the file is fetched again
   from the start.
3. When the size is right, the SHA-256 of the whole file is checked.
4. Only then is it renamed to its final name. A file with a final name is always complete
   and checked.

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

Log events: `already_complete`, `download_started`, `download_progress` (file and percent,
about every 10 seconds while a large file comes in), `file_downloaded`, `download_done`.
Every request carries the user agent `ifp-model-fetch` and no token or cookie.

It tries a failing request `MODEL_FETCH_RETRIES` times, waiting 1, 2, 4, 8 ... seconds in
between (at most 30). A try that brought new bytes before it broke does not count. An answer
that says the file is not there (HTTP 4xx) ends the job at once. Before a download it checks
that the volume can be written and has room for what is still missing.

## Exit codes

| Code | When | Message on stderr |
|---|---|---|
| 0 | The models are in place (downloaded now, or already complete). | |
| 1 | A file could not be downloaded. Also: a setting is missing or wrong, or names a model that is not pinned. | ``could not download <file> from <host>. Check the internet connection or the proxy settings, then run `docker compose up` again; finished files are kept.`` |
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

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/model-fetch/Dockerfile -t ifp/model-fetch .
docker build -f services/model-fetch/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` against a small model server on
`127.0.0.1` inside the build. The tests use no internet. The cases are in `TESTPLAN.md`.

## Measured

On one machine and one internet line.

- Test stage: 53 tests pass.
- In the full start the job fetched all 9 pinned files (2 631 MB) from the real site; every
  pinned size and SHA-256 matched. It took 6 minutes 23 seconds. This depends on the line.
- The second start logged `already_complete` and downloaded nothing.
- The pinned embedding server started on the 8 embedding files with no network, and the
  pinned language model server loaded the large file: both became healthy in the full start.
- The pin tool, run with `--keep-revisions`, printed a file equal to `pins.json`.
- An earlier build of this job (other file names, the same download code) was killed at 14
  percent of the large file and started again: it kept the finished files and continued the
  large one from where it stopped. Not repeated with this build*.
- Behind a web proxy: not tried*.

\* Not measured with this build.
