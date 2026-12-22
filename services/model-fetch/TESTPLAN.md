# Test plan: model-fetch

Unit tests in `tests/test_model_fetch.py`. They run while the stage `test` is built:

```
docker build -f services/model-fetch/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

## The cases of the full plan

The full plan is `docs/test-plans/job-model-fetch.md`. Its cases JMF-01 to JMF-08, and where
each is tested:

| Full plan | What | Tested by |
|---|---|---|
| JMF-01 | download from a fake file server, checksum matches: file under its final name, exit code 0 | cases 02, 04 |
| JMF-02 | the server returns other bytes: "does not match its pinned checksum", no file under the final name | cases 20, 21; for real: `checks/real.sh` part 2 |
| JMF-03 | the connection drops half-way, the job is run again: the second run completes | cases 19, 06, 07; for real: `checks/real.sh` part 5 |
| JMF-04 | files present and correct: no download, exit code 0 in seconds | case 05; for real: `checks/real.sh` part 4 |
| JMF-05 | a present file with a wrong checksum is fetched again | case 11 |
| JMF-06 | a request to a host not on the list is refused before any connection | cases 36, 37, 38, 39 |
| JMF-07 | the model list: repository, file, size, checksum, licence; licences Apache-2.0 and MIT | cases 01, 17, 18, 28 |
| JMF-08 | a real first start with internet: both models present, sizes, measured time | `checks/real.sh` part 3 |
| JMF-10 | a first start with no internet: plain message (the job's part of the case) | case 24; for real: `checks/real.sh` part 1 |

JMF-09 and JMF-11 to JMF-13 need the whole platform (Compose files, the other containers).
They are not tested here.

## Unit cases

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
| 17 | Every run logs each pinned model with revision and licence. |
| 18 | The notice file (`THIRD-PARTY-MODELS.md`) lists every pinned model with licence, revision and size. |
| 19 | A run that failed half-way is finished by the next run. |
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
| 36 | A redirect to a host that is not listed is refused before any connection. |
| 37 | A redirect to a listed host is followed (the list is changed in the test). |
| 38 | The list of download hosts: the model site and its file hosts, no look-alike names. |
| 39 | A redirect away from https or from the list is refused. |
| 45 | A server that ignores range and cuts every answer ends the job after a few tries (exit 1 after 1 + `MODEL_FETCH_RETRIES` requests, with the waits in between). |
| 46 | A line that breaks again and again still finishes while the file grows (more broken answers than `MODEL_FETCH_RETRIES`). |
| 47 | A file is written to the disk before it gets its final name (`fsync` of the file, the rename, `fsync` of the folder; `.complete` last). |

Case 28 also covers a pins file with no licence, an empty one and a placeholder. The numbers
40 to 44 are the cases in the running platform, further down.

## Checked against the real model site: `checks/real.sh`

```
sh services/model-fetch/checks/real.sh
```

Needs Docker, a POSIX shell, the internet and about 3 GB of disk. Not part of the build. The
platform does not have to run. `README.md` says more. Exit code 0 when every line holds.

| Part | Case | Expected |
|---|---|---|
| 1 | an empty volume and no network (`--network none`) | exit code 1; the message "could not download ... from huggingface.co. Check the internet connection ..."; the volume holds no file |
| 2 | the same image with the SHA-256 of `config.json` changed in its `pins.json` | exit code 2; "config.json does not match its pinned checksum. Nothing was installed."; no `config.json`, no `.part`, no `.complete`, no `checksums.json` in the volume |
| 3 | a first run on an empty volume (JMF-08) | exit code 0; `download_done` with `downloaded: 9`; both `model_pinned` lines with licence; every pinned file read again and equal to the pins: 9 files, 2 631 318 423 bytes; `.complete` and `checksums.json` there; the seconds are printed |
| 4 | a second run with no network (JMF-04) | exit code 0 in 60 seconds or fewer; last log line `already_complete`; no download started; names, sizes and times of last change of all files unchanged |
| 5 | the large file cut back to a `.part` file; the job started, killed after its first progress line, started again | `download_continued` for the large file; after the kill the `.part` file is larger than before, no file under the final name, no `.complete`; the second start ends with code 0, `kept: 8, downloaded: 1`; all 9 files equal to the pins |

## Checked in the running platform (the real site)

These need the internet and about 3 GB of disk. They are not part of the build.

| # | Case | How |
|---|---|---|
| 40 | A real first run fetches all 9 files; every pinned size and SHA-256 matches. | first `docker compose up --build`; `docker compose logs model-fetch` shows `download_done` with `downloaded: 9` |
| 41 | A second start reports `already_complete` and downloads nothing. | `docker compose up` again; `docker compose logs model-fetch` |
| 42 | The pinned embedding server starts on the 8 files with no network. | `embedding-<cell>` is healthy (its network is internal); alone: `tests/embedding/` |
| 43 | The pinned language model server loads the file with no network. | `local-llm-<cell>` is healthy (its network is internal) |
| 44 | The pins equal what the model site serves, and the site states the licences of `pins.json`. | `docker compose -f tools/compose.tools.yaml run --rm -T pin-models --keep-revisions` prints `pins.json` |

## Not tested

- A web proxy between the job and the model site*.
- A line so slow that a request times out again and again*.
- A redirect of the real model site to a host that is not listed (it did not happen)*.
- A crash of the machine (or of the virtual machine of Docker) right after a download. Case
  47 shows only the order of the steps*.
- The pin tool `tools/pin_models.py` has no unit test. It was run against the real site:
  it printed a file equal to `pins.json`, and it stopped with exit code 1 on a copy of the
  pins with a wrong licence and on one with no licence.

\* Not tried.
