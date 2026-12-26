# Test plan: embedding checks

Full plan: `docs/test-plans/embedding-model.md`. Contract: `docs/contracts/api/embedding.md`.

The checks run against a running server, not in a build:

```
docker compose -f tests/embedding/compose.yaml up --build --abort-on-container-exit --exit-code-from checks
sh tests/embedding/check.sh
```

`README.md` says what is needed and what was measured.

## Cases of the full plan

| Full plan | What | Where |
|---|---|---|
| EMB-01 | start with the fetched files and no internet: healthy, no download attempted | `check.sh` parts 1 and 2; `run_checks.py` lines `EMB-01`; `compose.yaml` (the checks start only after both servers are healthy) |
| EMB-02 | one sentence gives 384 numbers | `run_checks.py` lines `EMB-02` and `contract case 1` |
| EMB-03 | the same sentence twice, in a batch and alone: the same vector | `run_checks.py` lines `EMB-03` (two calls; alone and in a batch of 32; two servers) |
| EMB-04 | two near-identical sentences are closer than an unrelated one | `run_checks.py` line `EMB-04` |
| EMB-05 | a text longer than the model's limit: a clear error or documented truncation | `run_checks.py` lines `EMB-05`: cut at the end with `truncate` true, refused with `truncate` false |
| EMB-09 | from the server: no route to the internet | `check.sh` part 2, on the network of the check (not on the network of the platform) |
| EMB-14 | the health check command works in this image | `check.sh` part 1 runs the command of `docs/contracts/topology.yaml` with `bash` inside the server; `compose.yaml` holds the health check as the platform's Compose files have it |

EMB-06 to EMB-08 and EMB-10 to EMB-13 are not here. They need the builder, the query API,
the ask service or the running platform.

## Lines of `run_checks.py`

| Line starts with | Expected |
|---|---|
| `EMB-01 GET /health` | 200 within `WAIT_SECONDS` |
| `EMB-01 GET /info`, `model_id`, `max_input_length`, `max_client_batch_size`, `auto_truncate` | a JSON object; the model folder of the volume; 512; 32; true |
| `EMB-01 from the network of the server` | no connection opens to `1.1.1.1:443` or `example.com:443` |
| `EMB-02 one sentence` | one vector of 384 finite numbers |
| `EMB-02 "inputs" as one string` | the same single vector as an array of one text |
| `contract case 1` | two texts give two vectors of 384 numbers; each has length 1 within 0.001; they differ |
| `EMB-03 the same sentence in two calls` | largest difference of a number at most 0.000001 |
| `EMB-03 a batch of 32 short texts` | 32 vectors of 384 numbers; the seconds are printed |
| `EMB-03 a text gives the same vector alone and in a batch` | largest difference at most 0.0001, for the first, the eighth and the last text of the batch |
| `EMB-03 the vectors of a batch come in the order of the texts` | each of the three is nearest to its own place in the batch |
| `EMB-03 two servers` | largest difference at most 0.000001 (only with `EMBEDDING_URL_2`) |
| `EMB-04` | cosine of the near pair is more than 0.2 above the cosine with the unrelated sentence |
| `EMB-05 a text of 5,000 words with truncate true` | 200, one vector of 384 numbers, length 1 (contract case 3) |
| `EMB-05 the text is cut at the end` | two texts of 5,000 words with the same first 1,000 words and different ends give the same vector |
| `EMB-05 the first 40 words alone` | another vector |
| `EMB-05 a text over 512 tokens with truncate false` | refused: 422 `Validation`, JSON error body |
| `contract case 4 more than 32 inputs` | refused: 422 `Validation`, JSON error body. The contract says 413 |
| `limits an empty input` | refused: 400 `Empty`, JSON error body. The contract says 413 |
| `limits no input at all` | `"inputs": []` is refused: 400 `Empty` |
| `limits a request without "inputs"` | 422, body is not JSON |
| `limits a text that is one blank` | 200 with a vector: the image does not refuse it |
| `limits a long text without "truncate"` | 200: the image cuts it |
| `limits: after the refused calls` | the server still answers 200 |

A status or `error_type` other than the measured one fails the line, also when the request
is still refused: the table `MEASURED` in `run_checks.py` is what the image `cpu-1.10`
answered on 2026-12-22.

## Parts of `check.sh`

| Part | Expected |
|---|---|
| 0 | the volume exists and holds `.complete` and the 8 files of the embedding model |
| 1 | two servers get healthy by the health check command of the platform |
| 2 | no line of the server log names a download; the log says `Ready`; from inside the server the connection test opens a connection to `127.0.0.1:8000` (it works) and none to `1.1.1.1:443` or `example.com:443`; a server with `--network none` gets healthy |
| 3 | the only mount is the volume at `/models`, read-only; writing a new file and changing `config.json` fail inside the server, both with `Read-only file system` |
| 4 | `run_checks.py` ends with code 0 |
| 5 | both servers run, restart count 0, not stopped for lack of memory; names, sizes and times of last change of all files of the volume are as before |

## Not tested

- The answers 429, 500 and 503 of the contract*.
- The time limit of 10 seconds: a slower call prints a `note` line and fails nothing.
- `run_checks.py` has no unit tests of its own. It was run against the real image; one line
  failed while its expected status was wrong (413 where the image answers 422), which shows
  that a wrong status is noticed.

\* Not tried.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- EMB-06: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): search quality inside a build: needs the builder, the query API and a judged question set (L3).
- EMB-07: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): search quality inside a build, as EMB-06.
- EMB-10: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): the network membership of the embedding server, covered in substance by the Compose tests and the barrier suite.
- EMB-11: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): search quality inside a build, as EMB-06.
- EMB-12: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): search quality inside a build, as EMB-06.
- EMB-13: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): search quality inside a build, as EMB-06.
