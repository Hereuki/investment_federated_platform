# Test plan - one-shot job `model-fetch`

| | |
|---|---|
| Element | `model-fetch`: downloads the two model files once |
| Folder | `services/model-fetch/` |
| Design | sections 2.1, 7.4, 7.9, 7.10; fix H6; the owner's rule on models |
| Enforcement | none; it is the one moment a job of the default start uses the internet |

## What it must do

1. Download into the shared `models` volume:
   - the language model `Qwen/Qwen3-4B-GGUF`, file `Qwen3-4B-Q4_K_M.gguf` (2.33 GB, Apache-2.0);
   - the embedding model `BAAI/bge-small-en-v1.5` (0.12 GB, MIT).
2. Check each file against a **pinned checksum** written in the repository; record the licence beside it.
3. Download to a temporary name and rename only after the checksum matched.
4. Do nothing on a later start when the files are present and their checksums match.
5. Need no sign-in, no token and no key.
6. With `LOCAL_ROUTE=stub`, still fetch the embedding model; the language model may be skipped*.
7. Print plain progress (which file, how much), because this is the longest wait of a first start.

## What it must refuse

- Keeping a file whose checksum does not match: it is deleted and the job fails with a plain message.
- Downloading from any host not on its short list.
- Leaving a half-downloaded file under the final name.
- Running with more access than it needs: it is on the `fetch-egress` network only while it runs, and mounts only
  the `models` volume.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JMF-01 | L1 | Unit: download from a fake file server; checksum matches | The file appears under its final name; exit code 0 | fix H6 |
| JMF-02 | L1 | The fake server returns different bytes | The job fails with "checksum does not match"; no file is left under the final name | pinned checksum |
| JMF-03 | L1 | The connection drops half-way; the job is run again | The second run completes; no corrupt file is ever under the final name | review 1 finding 1.8 |
| JMF-04 | L1 | Files already present and correct | No download; exit code 0 in seconds | design 7.4 |
| JMF-05 | L1 | A present file with a wrong checksum | It is fetched again | pinned checksum |
| JMF-06 | L1 | A request to a host not on the list (unit: the address list is changed in a fixture) | Refused before any connection | design 7.2 |
| JMF-07 | L1 | The repository's model list | Each entry has repository name, file name, size, checksum and licence; licences are Apache-2.0 and MIT | review 1 finding 1.16 |
| JMF-08 | L4 | A real first start with internet | Both files are present; sizes are about 2.33 GB and 0.12 GB; the measured download time is recorded | shape 8 |
| JMF-09 | L4 | A second start with the network cable out (Docker network disconnected in the test) | The stack starts: nothing needs the internet once the files are there | owner's hand-over rule |
| JMF-10 | L4 | A first start with no internet | The job fails with a plain message saying which file is missing and that the internet is needed once; `welcome` reports it | hand-over |
| JMF-11 | L4 | The volume as seen by `local-llm-eu`, `local-llm-us`, `embedding-eu`, `embedding-us` | The same files, mounted read-only; stored once | fix H6 |
| JMF-12 | L4 | In the Compose files: the job | Only `fetch-egress` and the `models` volume; no Docker socket; log rotation | owner's hand-over rule |
| JMF-13 | L4 | After the job ended: containers on the `fetch-egress` network | None (no standing container is a member; the `llm-egress` proxies are on `<cell>-egress`) | design 7.2 |

## Test data

- A fake file server for the unit tests; small fixture files with known checksums.

## How to run

```
docker compose build python-base
docker build --target test services/model-fetch
docker compose run --rm model-fetch
```
