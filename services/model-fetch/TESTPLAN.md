# Test plan: model-fetch

Unit tests in `tests/test_model_fetch.py`. They run while the stage `test` is built:

```
docker build -f services/model-fetch/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | The pins file of the image pins the two models of the contract. |
| 02 | A first run downloads every file to its place. |
| 03 | Every request names the pinned revision. |
| 04 | Checksums json and complete say what is there. |
| 05 | A second run uses no network and changes nothing. |
| 06 | A partial file is continued not started again. |
| 07 | A broken connection is continued with range. |
| 08 | A server without range support still gives the right file. |
| 09 | A redirect to another address is followed. |
| 10 | A right file already there is kept and only the rest is fetched. |
| 11 | A damaged file is fetched again. |
| 12 | Short server errors are tried again. |
| 13 | Complete is written only when every file is there. |
| 14 | Changed pins are not taken for complete. |
| 15 | Progress is logged with file and percent. |
| 16 | Requests carry the user agent and no token or cookie. |
| 20 | A wrong checksum is refused and nothing is put in place. |
| 21 | A file of another size is refused. |
| 22 | A model that is not pinned is refused before any request. |
| 23 | A file the server does not have is refused without retries. |
| 24 | No connection gives a plain message after a few tries. |
| 25 | A server that always fails ends the job. |
| 26 | A target outside the models folder is refused. |
| 27 | A target that climbs out of the models folder is refused. |
| 28 | A pins file that does not pin properly is refused. |
| 29 | Too little free disk is refused before the download. |
| 33 | A volume that cannot be written is refused before the download. |
| 35 | A full disk while the lists are written is a volume error (exit 3, no traceback). |
| 30 | A link in the place of a model file is refused. |
| 31 | Wrong settings stop the job. |
| 32 | The job as a process refuses a missing volume. |
| 34 | Every setting but the three common ones has the default of the contract. |

## Checked in the running platform (the real site)

These need the internet and about 3 GB of disk. They are not part of the build.

| # | Case | How |
|---|---|---|
| 40 | A real first run fetches all 9 files; every pinned size and SHA-256 matches. | first `docker compose up --build`; `docker compose logs model-fetch` shows `download_done` with `downloaded: 9` |
| 41 | A second start reports `already_complete` and downloads nothing. | `docker compose up` again; `docker compose logs model-fetch` |
| 42 | The pinned embedding server starts on the 8 files with no network. | `embedding-<cell>` is healthy (its network is internal) |
| 43 | The pinned language model server loads the file with no network. | `local-llm-<cell>` is healthy (its network is internal) |
| 44 | The pins equal what the model site serves. | `docker compose -f tools/compose.tools.yaml run --rm -T pin-models --keep-revisions` prints `pins.json` |

## Not tested

- A web proxy between the job and the model site*.
- A line so slow that a request times out again and again*.
- Killing the job in the middle of the large file and starting again, with this build*.

\* Not tried.
