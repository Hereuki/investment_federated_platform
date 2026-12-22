# keys-init

The image `ifp/keys-init`. A job: it runs once per cell at the start
(`keys-init-eu`, `keys-init-us`) and exits.

## What it does

It makes this cell's keys in the keys volume. It makes only what is missing.
**It never replaces a key.** The reset is `docker compose down -v`.

The identities come from the generated file `deploy/compose/identities.json`, copied to
`/app/identities.json`. `volumes-init` reads the same file. Contract:
`docs/contracts/api/jobs.md`, section 3.

The files (`docs/contracts/tokens.md`, section 1.4), under `/keys`:

| File | What |
|---|---|
| `private/<identity>/assertion.key` | Ed25519 private key, PKCS#8 PEM. One per identity: 8 agents, 17 platform services, `sys-sample-dashboard`, `wall-tests`. |
| `private/session-service/session.key` | Ed25519. Signs session tokens and approval tokens. |
| `private/<query service>/envelope.key` | Ed25519. For `query-api`, `steward-query`, `systems-query`, `xregion-query`. |
| `private/audit-service/chain.key`, `content-hash.key`, `payload-master.key` | 32 random bytes each. |
| `private/ask-service/question-hash.key` and `private/llm-gateway/question-hash.key` | 32 random bytes. **The same value in both.** |
| `private/portal/django-secret.key` | 64 random characters. |
| `private/portal/token-enc.key` | 32 random bytes. |
| `public/assertion/<identity>.pub`, `public/session/session-service.pub`, `public/envelope/<query service>.pub` | The public key of each pair, SubjectPublicKeyInfo PEM. |
| `public/keys.json` | The index of the public keys. Written last. |

72 files in all. Private files have mode 400, public files 444. Everything belongs to uid
10001.

Formats chosen here, where the contract leaves a choice:

- "32 random bytes as base64url" is written without `=` padding (43 characters) and with a
  line end. A reader should strip white space and accept the value with or without padding.
- "64 random characters" are letters, digits, `-` and `_`, followed by a line end.

`keys.json` lists every `.pub` file that is there, sorted:
`{"kid": "<cell>.<identity>.<use>", "use": ..., "identity": ..., "file": "<use>/<identity>.pub"}`.
It is a list, not a key, so it is written again when the set of public keys changes.

### How "never replace" is kept

A file is written under a temporary name in the same folder and then linked to its final
name. Linking fails if the final name exists. So an existing file cannot be replaced, two
runs at the same time cannot overwrite each other, and a reader never sees half a file.

| Found in the volume | What the job does |
|---|---|
| private and public key, and they match | keeps both |
| private key, no public key | makes the public key again from the private key |
| public key, no private key | refuses: a new private key would not match |
| a pair that does not match | refuses |
| a file that is not a key of the right kind | refuses, and leaves the file as it is |
| one of the two question-hash keys | copies its value to the other |
| two different question-hash keys | refuses |

"Refuses" means exit code 2 and a plain message that names the file. Nothing is repaired by
guessing.

### Outside systems

If the repository has `systems/<system>/public_key.pem`, the system brings its own key. The
job copies it to `public/assertion/sys-<system>.pub` and makes no private key for it. The
sample system has no such file, so its pair is made here. The Dockerfile copies the folder
`systems/` into the image when it exists.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | `eu` or `us`. It becomes the first part of every `kid`. | `<cell>` |
| `IFP_REGION` | text | Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | This image accepts only `keys-init`. | `keys-init` |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. User 10001, read-only root file system, no network. Volume:
the cell's keys volume at `/keys`, writable. The folders are made by `volumes-init`, which
must have run first; a volume that still belongs to root is refused with a plain message.

Logs hold counts only. A key, or any part of one, is never printed.

## Exit codes

| Code | When |
|---|---|
| 0 | Done, also when every key was already there. |
| 1 | A setting is missing or wrong. |
| 2 | The keys could not be made, or the files in the volume do not fit together. |

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/keys-init/Dockerfile -t ifp/keys-init .
docker build -f services/keys-init/Dockerfile --target test .
```

The second command runs the unit tests of `tests/`. The cases are in `TESTPLAN.md`.

## Measured

- Test stage: 44 tests pass.
- On a volume prepared by `volumes-init`: the first run made 71 files and the index. The
  second run made nothing, and a checksum over all 72 files was the same before and after.
  In the full start each cell logged `keys_ready` with 71 created, then 71 present on the
  second start.
- On a volume that still belonged to root the job stopped with code 2 and a plain message.
