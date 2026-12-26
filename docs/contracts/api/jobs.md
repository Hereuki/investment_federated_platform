# jobs: the one-shot containers of the start-up

Terms used here:

- **Job**: a container that does one task and exits. Docker Compose can make other containers
  wait until a job has exited with code 0 ("completed").
- **Exit code**: the number a program returns when it ends; 0 means success.
- **Volume**: a named piece of storage that outlives containers. `docker compose down -v`
  removes all of them and so resets the platform.
- **Idempotent**: safe to run again; the second run finds its work done and changes nothing.

This file covers six jobs, and from branch 46 the two steward loaders (section 7). Every one is
idempotent, has no listener and is called by nobody. The data jobs `seed-data`, `ref-publish`
and `ingest-batch` are in `api/ingest.md`.

| Job | Exists | Image | Does |
|---|---|---|---|
| `preflight` | once | `ifp/preflight` (`services/preflight/`) | warns if the machine is too small |
| `volumes-init`, `volumes-init-<cell>` | once, and once per cell | `ifp/volumes-init` (`services/volumes-init/`) | creates folders in shared volumes and gives them to uid 10001 |
| `keys-init-<cell>` | per cell | `ifp/keys-init` (`services/keys-init/`) | makes the cell's keys |
| `model-fetch` | once | `ifp/model-fetch` (`services/model-fetch/`) | downloads the two model files |
| `first-builds-<cell>` | per cell | `ifp/first-builds` (`services/first-builds/`) | queues the standing builds and reports how they went |
| `welcome` | once | `ifp/welcome` (`services/welcome/`) | waits for the doors and prints the banner |
| `steward-loader-ro-<cell>`, `steward-loader-allwalls-<cell>` | per cell, from branch 46 (profile `steward-neo4j`; default start from branch 53) | `ifp/steward-loader` (`services/steward-loader/`) | copy the record's current slice for the steward instances (drawing 07) |

Order (`topology.yaml`, `depends_on`): `preflight`, `volumes-init` and `volumes-init-<cell>`
start first, with nothing to wait for. `keys-init-<cell>` waits for `volumes-init-<cell>`;
`model-fetch` for `volumes-init`. `first-builds-<cell>` waits for ingestion and the services a
build needs. `welcome` waits for every job of both cells and for the doors. The steward loaders
wait for `ingest-batch-<cell>` (section 7).

Common rules: logs are JSON lines as everywhere (`README.md`, 4.5), except the text `preflight`
and `welcome` print for a person. No job writes an audit event (none of them is allowed to call
`audit-service`); what `first-builds` causes is audited by `registry-api` and
`projection-builder`.

---

## 1. `preflight`

### Purpose

Tells the person, in plain words and before anything heavy starts, whether Docker has enough
memory and disk. It never stops the start.

### Runs as

No network, no volume, 64 MiB, runs as uid 10001.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREFLIGHT_MIN_MEMORY_GB` | integer | `32` until branch 43; `81` from branch 44; `73` from branch 54 | warn below this much memory. From branch 44 it is the host figure the owner accepted on 2026-12-25 (`topology.md` 7.1): 81 GiB for Docker during the migration, 73 GiB after it |
| `PREFLIGHT_MIN_DISK_GB` | integer | `30` | warn below this much free disk |
| `PREFLIGHT_MIN_CPUS` | integer | `5` (from branch 44) | warn below this many processors: the Neo4j slots and `local-llm` then share processors (no disjoint sets; `api/neo4j-supervisor.md`) |

### Inputs

| Value | How it is read |
|---|---|
| Memory Docker really has | `MemTotal` of `/proc/meminfo` inside the container. Under Docker Desktop this is the memory of Docker's virtual machine, not of the Windows host |
| Free disk Docker really has | free space of the container's root file system, which lies on Docker's disk image |
| Processors | the number of processors visible (printed only) |

### Output (stdout, plain text)

When both values are enough:

```
preflight: Docker has 47.0 GB of memory, 112.4 GB of free disk, 12 processors. OK.
```

When one is too small (one block per problem, then the same last line):

```
WARNING: Docker has only 15.6 GB of memory. The platform is sized for 48 GB and needs at least 32 GB.
         Containers may be stopped by the system and answers will be slow.
         Raise the limit in Docker Desktop (Settings > Resources > Memory), then start again.
WARNING: Docker has only 12.3 GB of free disk. At least 30 GB are needed for images, models and data.
         Free space or raise the disk limit in Docker Desktop (Settings > Resources).
preflight: Docker has 15.6 GB of memory, 12.3 GB of free disk, 8 processors. Starting anyway.
```

GB means 2^30 bytes, one decimal. Docker reports a little less memory than its own setting
says (the Linux kernel keeps some for itself), so a Docker set to exactly "32 GB" gets the
memory warning. That is accepted: the warning is a line of text and nothing stops.

**From branch 44** (drawing 07) the memory text names the host figure, and the job warns when
fewer than `PREFLIGHT_MIN_CPUS` processors are visible:

```
WARNING: Docker has only 62.7 GB of memory. The platform is sized for 81 GB during the Neo4j
         migration (73 GB after it) and needs at least 81 GB.
         Containers may be stopped by the system and answers will be slow.
         Raise the limit in Docker Desktop (Settings > Resources > Memory), then start again.
WARNING: Docker has only 4 processors. The Neo4j slots and the local model will share them,
         so answers that run a graph algorithm will be slower.
```

The figure follows `PREFLIGHT_MIN_MEMORY_GB` ("sized for 81 GB during the Neo4j migration" from
branch 44; from branch 54 "sized for 73 GB"). The owner raises Docker's memory to about 84 GiB
before the switch branches (`docs/design/left-out.md`, item 24).

### Exit codes

Always 0, also when a value cannot be read (it then prints
`preflight: could not read the memory size; continuing.`).

---

## 2. `volumes-init` and `volumes-init-<cell>`

### Purpose

A new named volume belongs to root, and every in-house container runs as uid 10001. This job
creates the folders other containers mount (Compose mounts sub-folders of a volume, and they
must exist first) and gives them to uid and gid 10001. It writes no file content.

### Runs as

Runs as root (the only in-house container that does), with the capabilities `CHOWN`,
`DAC_OVERRIDE` and `FOWNER` and no other; no network; 64 MiB.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `VOLUMES_INIT_SCOPE` | string | required | `global` or `cell` |
| `VOLUMES_INIT_SLOTS` | integer | `10` | cell scope: number of Ontop slot folders (until branch 54) |
| `VOLUMES_INIT_GRAPH_SLOTS` | integer | `0` until branch 43; `10` from branch 44 | cell scope: number of Neo4j slot folders `neo4j-slot-<nn>/` (always the largest Neo4j pool, so a switch branch changes no job setting; an unused folder stays empty) |
| `VOLUMES_INIT_UID`, `VOLUMES_INIT_GID` | integer | `10001` | the owner to set |
| `IFP_CELL` | string | cell scope: required | used in log lines only |

### What it creates

Scope `global`:

| Mount | Folders (owner 10001:10001, mode `0755`) |
|---|---|
| `/vol/models` (volume `models`) | `.`, `llm/`, `embedding/` |
| `/vol/global-ref` (volume `global-ref`) | `.` |

Scope `cell`:

| Mount | Folders | Mode |
|---|---|---|
| `/vol/keys` (volume `<cell>-keys`) | `private/`, one `private/<identity>/` for every identity, `public/`, `public/assertion/`, `public/session/`, `public/envelope/` | private folders `0700`, public folders `0755` |
| `/vol/slots` (`<cell>-slots`) | `slot-01/` ... `slot-<VOLUMES_INIT_SLOTS>/` (two digits; Ontop, until branch 54); from branch 44 also `neo4j-slot-01/` ... `neo4j-slot-<VOLUMES_INIT_GRAPH_SLOTS>/` (the builder writes `assignment.json` and `export/` inside) | `0750` |
| `/vol/steward-ro-copy` (`<cell>-steward-ro-copy`), `/vol/steward-allwalls-copy` (`<cell>-steward-allwalls-copy`), from branch 46 | `.`, `a/`, `b/` | `0750` |
| `/vol/build-creds` (`<cell>-build-creds`) | `.` | `0750` |
| `/vol/landing` (`<cell>-landing`) | `.` | `0755` |
| `/vol/audit-anchor` (`<cell>-audit-anchor`) | `.` | `0700` |
| `/vol/status` (`<cell>-status`) | `.` | `0755` |

The identities are those with a signing key (`tokens.md`, section 1.3): the eight agent
containers, the platform services, `xregion-broker`, `wall-tests`, and `sys-<system>` for every
folder under `systems/`. The list is one generated file, `deploy/compose/identities.json`
(`{ "identities": ["agent-client-m001", "..."] }`), written by `tools/render_compose.py` from
`topology.yaml` and `systems/`, and copied into this image and into `ifp/keys-init`.

Rules: an existing folder keeps its content; ownership and mode are set again on the folders
listed (not on files inside, which their writers own already); nothing is ever deleted. Volumes
of third-party images (databases, Kafka) are not touched. Nor are the Neo4j data volumes
(`<cell>-neo4j-slot-<nn>-data` and the four steward data volumes, from branches 44 and 46): the
image `ifp/neo4j-slot` holds `/slot` owned by 10001, and Docker gives a new, empty named volume
the owner of the image path it is mounted on* (to be checked in branch 42; if it does not hold,
this job mounts them too).

### Exit codes

| Code | Meaning |
|---|---|
| 0 | every folder exists with the right owner and mode |
| 1 | a folder could not be created or changed (the message names it) |
| 2 | bad settings (unknown scope; a mount point is missing) |

---

## 3. `keys-init-<cell>`

### Purpose

Makes every key of one cell, once, into the volume `<cell>-keys`: the signing key pair of each
identity, the session key, the envelope keys and the symmetric keys. It never replaces a key
that exists. The reset is `docker compose down -v`.

### Runs as

Volume `<cell>-keys` at `/keys` (read-write); no network; 64 MiB; uid 10001. Waits for
`volumes-init-<cell>` completed. The image holds `deploy/compose/identities.json` and, for
systems that bring their own key, `systems/<system>/public_key.pem`.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL` | string | required | goes into every key id (`<cell>.<identity>.<use>`) |
| `KEYS_DIR` | string | `/keys` | where to write |

### Output

Exactly the files of `tokens.md`, section 1.4. In short:

| File | Content | Mode |
|---|---|---|
| `private/<identity>/assertion.key` | Ed25519 private key, PKCS#8 PEM; one per identity | `0400` |
| `public/assertion/<identity>.pub` | the matching public key, SubjectPublicKeyInfo PEM | `0444` |
| `private/session-service/session.key`, `public/session/session-service.pub` | Ed25519 pair for session and approval tokens | `0400`, `0444` |
| `private/<instance>/envelope.key`, `public/envelope/<instance>.pub` for `query-api`, `steward-query`, `systems-query`, `xregion-query` | Ed25519 pairs for envelopes | `0400`, `0444` |
| `private/audit-service/chain.key`, `content-hash.key`, `payload-master.key` | each 32 random bytes as base64url, one line | `0400` |
| `private/ask-service/question-hash.key`, `private/llm-gateway/question-hash.key` | 32 random bytes as base64url; **the same value in both** | `0400` |
| `private/portal/django-secret.key` | 64 random characters | `0400` |
| `private/portal/token-enc.key` | 32 random bytes as base64url | `0400` |
| `public/keys.json` | the index of all public keys; **written last** | `0444` |

All randomness comes from the operating system's secure source.

### Rules

| Case | Behaviour |
|---|---|
| a file exists | left as it is, whatever its content |
| a private key exists, its public file is missing | the public file is derived from the private key |
| a public assertion key exists with no private key, and the identity is a system with `systems/<system>/public_key.pem` | correct: the system keeps its private key itself. The file is copied from the repository if it is missing |
| a public key exists with no private key otherwise | the volume is inconsistent: exit 1, nothing written |
| one `question-hash.key` exists, the other is missing | the existing one is copied |
| both exist and differ | exit 1 |
| every file | written as `<name>.tmp`, flushed, renamed |
| `public/keys.json` | rebuilt on every run from the public files present, sorted by `kid`; written last, so a reader that sees it sees every key it names |

`public/keys.json` (format of `tokens.md`, 1.4):

```json
{
  "cell": "eu",
  "keys": [
    { "kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service",
      "file": "assertion/ask-service.pub" },
    { "kid": "eu.query-api.envelope", "use": "envelope", "identity": "query-api",
      "file": "envelope/query-api.pub" },
    { "kid": "eu.session-service.session", "use": "session", "identity": "session-service",
      "file": "session/session-service.pub" }
  ]
}
```

Services that only verify (until branch 54: `ontop-slot-01` ... `ontop-slot-10`,
`ontop-steward`, `ontop-steward-allwalls`; from branch 44 `neo4j-slot-01` ... `neo4j-slot-10` and
from branch 46 `neo4j-steward-a`, `neo4j-steward-b`, `neo4j-steward-allwalls-a`,
`neo4j-steward-allwalls-b`; `audit-anchor`) get no key. The two steward loaders call no service
and get no key either. No key value is ever logged; the job logs
counts: `{"event": "keys_ready", "detail": {"present": 0, "created": 42}}`.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | every key file and `keys.json` exist |
| 1 | the volume is inconsistent (see the rules); nothing was changed |
| 2 | the volume is not writable, or a folder `volumes-init` should have made is missing |

Every in-house service of the cell waits for this job. A non-zero code therefore stops the
cell's start, with the reason in this job's log.

---

## 4. `model-fetch`

### Purpose

Downloads the language model file and the embedding model once into the shared volume `models`
and proves by checksum that they are the pinned files. It is the only container of the default
start, besides `llm-egress`, with a route to the internet.

### Runs as

Network `fetch-egress` (not internal; no other member); volume `models` at `/models`
(read-write); 256 MiB; uid 10001. Waits for `volumes-init` completed. `local-llm-<cell>` and
`embedding-<cell>` wait for it and mount the volume read-only.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `MODEL_LLM_REPO` | string | `Qwen/Qwen3-4B-GGUF` | repository of the language model |
| `MODEL_LLM_FILE` | string | `Qwen3-4B-Q4_K_M.gguf` | the one file fetched from it (2.33 GB, Apache-2.0) |
| `MODEL_LLM_TARGET` | string | `/models/llm/Qwen3-4B-Q4_K_M.gguf` | where it is written |
| `MODEL_EMBED_REPO` | string | `BAAI/bge-small-en-v1.5` | repository of the embedding model (0.12 GB, MIT) |
| `MODEL_EMBED_TARGET` | string | `/models/embedding/bge-small-en-v1.5` | folder its files are written to |
| `MODEL_FETCH_BASE_URL` | string | `https://huggingface.co` | download host |
| `MODEL_FETCH_RETRIES` | integer | `5` | tries per file |
| `MODEL_FETCH_TIMEOUT_SECONDS` | integer | `60` | per connection and per read, not per file |
| `HTTPS_PROXY`, `NO_PROXY` | string | unset | honoured if set, for networks that need a proxy |

### Inputs

`services/model-fetch/pins.json`, baked into the image: for each repository the pinned revision
(a commit id, never a branch name) and, for each file, its size and SHA-256. Shape:

```json
{
  "pins_version": 1,
  "models": [
    { "repo": "Qwen/Qwen3-4B-GGUF", "revision": "<40 hex: the pinned commit>",
      "files": [ { "path": "Qwen3-4B-Q4_K_M.gguf", "bytes": "<integer>", "sha256": "<64 hex>" } ] },
    { "repo": "BAAI/bge-small-en-v1.5", "revision": "<40 hex>",
      "files": [ { "path": "config.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "tokenizer.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "tokenizer_config.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "special_tokens_map.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "vocab.txt", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "modules.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "1_Pooling/config.json", "bytes": "<integer>", "sha256": "<64 hex>" },
                 { "path": "onnx/model.onnx", "bytes": "<integer>", "sha256": "<64 hex>" } ] }
  ]
}
```

No real value is stated in this contract (`bytes` is a JSON integer). The committed
`services/model-fetch/pins.json` must hold the real values, so that the first start needs no
extra step: a `pins.json` that still holds an angle bracket makes the image build fail (its
`test` build target checks the shape). The developer tool `tools/pin_models.py` writes them: it
reads the repository's current commit id and each file's size and SHA-256 from the download host
and rewrites `pins.json`; a person reviews and commits the result. Container equivalent:
`docker compose -f tools/compose.tools.yaml run --rm -T pin-models > pins.new.json` (build the
tool first with `... build pin-models`). The container prints the new file to stdout and
writes nothing else there, because no folder of the repository may be mounted; the person
reviews `pins.new.json` and moves it over `services/model-fetch/pins.json`. It is run when a
model is first pinned and when a pin is changed on purpose, never at start. The file list of the embedding model is
what the CPU image of the embedding server loads (tokenizer, pooling settings, the ONNX model).

### What a run does

1. If `/models/.complete` exists and its `pins_sha256` equals the SHA-256 of `pins.json`:
   exit 0 at once, without touching the network.
2. For each pinned file: the target is `MODEL_LLM_TARGET` for the language model and
   `MODEL_EMBED_TARGET/<path>` for the embedding files. If the target exists with the pinned
   size and SHA-256, skip it.
3. Otherwise download
   `<MODEL_FETCH_BASE_URL>/<repo>/resolve/<revision>/<path>` to `<target>.part`. A partial
   `.part` file is continued with an HTTP `Range` request. Redirects are followed. The request
   carries no token, no cookie and the user agent `ifp-model-fetch`.
4. Check size and SHA-256. Match: rename `.part` to the target. Mismatch: delete the `.part`
   file and count a failed try.
5. When every file is in place, write `/models/checksums.json` (what was verified), then
   `/models/.complete`, each by temporary name and rename, in this order.

Tries. `MODEL_FETCH_RETRIES` is the number of failed tries **in a row** after which a file is
given up; a try that brought new bytes sets the count back to zero, so a large file over a poor
line can go on.

| What happened in a try | Counts as a failed try | Then |
|---|---|---|
| the connection broke or timed out, or the host answered with an error, and the `.part` file did not grow | yes | wait 1 second, doubling up to 30, and try again |
| the connection broke after the `.part` file grew | no | try again, continuing with `Range` |
| the host answered 400, 401, 403, 404 or 410 (the file or the revision does not exist, or access is refused) | - | give up on this file at once: exit code 1. Trying again cannot help |
| the host answered 416 (it does not accept the partial file) | yes | the `.part` file is deleted; the next try starts from the first byte |
| size or SHA-256 of the finished file does not match | yes | the `.part` file is deleted; the next try starts from the first byte. After `MODEL_FETCH_RETRIES` such tries: exit code 2 |

No file gets more than 200 requests in all, however much each one brought.

Before the first download: a `pins.json` that cannot be read, or a model named by the settings
that has no pin, ends the run with exit code 1 and a plain line that names it. Any other error
of the volume (no space left, a folder that cannot be made) ends with exit code 3.

`/models/checksums.json`:

```json
{
  "verified_at": "2026-12-21T08:02:11Z",
  "files": [
    { "path": "llm/Qwen3-4B-Q4_K_M.gguf", "repo": "Qwen/Qwen3-4B-GGUF", "revision": "<40 hex>",
      "bytes": "<integer>", "sha256": "<64 hex>" },
    { "path": "embedding/bge-small-en-v1.5/onnx/model.onnx", "repo": "BAAI/bge-small-en-v1.5",
      "revision": "<40 hex>", "bytes": "<integer>", "sha256": "<64 hex>" }
  ]
}
```

`/models/.complete`: `{ "complete": true, "pins_sha256": "<64 hex>" }`.

Progress is logged every 10 seconds per file
(`{"event": "download_progress", "detail": {"file": "Qwen3-4B-Q4_K_M.gguf", "percent": 41}}`),
so a person watching the first start sees why it takes minutes.

### Exit codes

| Code | Meaning | What the person sees |
|---|---|---|
| 0 | all files present and verified | the model containers start |
| 1 | a file could not be downloaded after `MODEL_FETCH_RETRIES` tries | "model-fetch: could not download <file> from <host>. Check the internet connection or the proxy settings, then run `docker compose up` again; finished files are kept." |
| 2 | a file's checksum did not match after `MODEL_FETCH_RETRIES` tries | "model-fetch: <file> does not match its pinned checksum. Nothing was installed." |
| 3 | the volume is not writable or has too little free space (checked before the download) | the message names the space needed |

A non-zero code keeps `local-llm`, `embedding` and therefore `welcome` from starting; nothing
unverified is ever left under a final name.

---

## 5. `first-builds-<cell>`

### Purpose

Makes the demo usable at first start: it asks the real builder, through the real queue, for the
eight standing builds of the cell, waits until each is live or has failed, and writes what
happened to the status volume for `welcome`. It never blocks the start: it always exits 0.

### Runs as

Network `<cell>-control`; volume `<cell>-status` at `/status` (read-write); 64 MiB. Keys:
`private/first-builds/assertion.key` and the public folder. Image holds
`generated/policy/data.json`, `generated/contracts/` (and the other generated folders listed in
`generated-layout.md`, 7.1). Waits for `ingest-batch-<cell>` completed and for `registry-api`,
`projection-builder`, `embedding`, `opa`, `catalog-api`, `audit-service`, `session-service`
healthy.

Calls: `registry-api-<cell>` only (assertion; `allowed_calls`: "queue the standing builds; poll
their state").

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=first-builds` |
| `REGISTRY_URL` | string | required | `http://registry-api-<cell>:8000` |
| `FIRST_BUILDS_TIMEOUT_SECONDS` | integer | `1500` | how long to wait for the builds in all |
| `FIRST_BUILDS_STATUS_FILE` | string | `/status/first-builds.json` | where the outcome is written |
| `FIRST_BUILDS_POLL_SECONDS` | integer | `5` | pause between polls |

### What a run does

1. Read `standing_builds` from `generated/policy/data.json` (entries `{ "agent", "scope" }`,
   `scope` a slug). For each: `wall_scope` = `<cell>-<scope>`; `projection` = the projection of
   that agent's contract.
2. For each, `POST /v1/build-requests` on the registry (`api/registry-api.md`, 5.6):

   ```json
   { "projection": "risk", "wall_scope": "eu-m001", "kind": "standing", "time_mode": "latest",
     "as_of": null, "known_at": null, "requested_by": "service:first-builds",
     "reason": "first_start", "only_if_no_live_build": true,
     "rebuild_if_older_than_seconds": 302400 }
   ```

   A live build that exists already and was published less than 84 hours ago (a second
   `docker compose up`) is reported as `live` and nothing is queued. A live build older than
   that is rebuilt: 84 hours is half of the contracts' `max_build_age_hours` (168), so a stack
   restarted after days never serves a view that is about to be refused as too old. The old build
   stays live until the new one is published. Between restarts the builder keeps builds fresh
   by itself (`api/projection-builder.md`, section 14). While the registry answers 503 the call is retried (1 s, doubling to 10 s)
   inside the time limit.
3. Poll `GET /v1/build-requests/{request_id}` for each request every `FIRST_BUILDS_POLL_SECONDS`
   until every one is `done`, `failed` or `refused`, or the time limit has passed.

**Builds on either engine** (drawing 07, from branch 44). The job does not know engines: it
queues the same requests, and a request is `done` when its build is live, on whichever pool or
pools its projection publishes to (`REGISTRY_ENGINE_<PROJECTION>`, `api/registry-api.md`). A
build of a switching agent is live only after it passed in both pools, so it may take longer
(a Neo4j load takes 74 to 85 s at `build_row_cap`, measured in branch 40). Up to branch 46
every standing build is on Ontop (its pool exists until branch 54), and JFB-06 is unchanged;
from branch 47 the switched agents' builds are on Neo4j slots. The banner's "Views built" counts
live builds the same way on both engines.
4. Write the status file after step 2 and after every change (temporary name, then rename), so
   it is always complete JSON.

Status file:

```json
{
  "version": 1,
  "cell": "eu",
  "started_at": "2026-12-21T08:20:04Z",
  "finished_at": "2026-12-21T08:23:41Z",
  "complete": true,
  "timed_out": false,
  "builds": [
    { "agent": "research", "projection": "research", "scope": "public", "wall_scope": "eu-public",
      "state": "live", "failure_code": null },
    { "agent": "risk", "projection": "risk", "scope": "m002", "wall_scope": "eu-m002",
      "state": "failed", "failure_code": "publish_test_failed" }
  ],
  "summary": { "total": 8, "live": 7, "failed": 1, "pending": 0 }
}
```

| Field | Meaning |
|---|---|
| `complete` | false while the job runs; true when it has written its last word |
| `timed_out` | true if the time limit passed with builds still pending |
| `builds[].state` | `live` (request `done`), `failed` (request `failed` or `refused`), `pending` (queued or building when the file was written) |
| `builds[].failure_code` | the registry's `failure_code` or `refusal_code`; null otherwise. A code only: no business content |

The file holds agent, scope, state and a code per build, nothing else.

### Exit codes

Always 0: all live, some failed, timed out, or the registry never answered (then every build is
`pending`, `timed_out` is true). The builder keeps working after this job has ended; a build
that finishes later is live all the same, it is only missing from the banner.

`FIRST_BUILDS_TIMEOUT_SECONDS` (1500) changes only what the banner says. It was 900 until every
standing build loaded into a Neo4j slot one after the other (branch 52: a clean start took over 900 s);
the slots load one build at a time per cell. On a slow machine eight builds may take longer; they then show as `still building` and go live later without any action.
No request is cancelled when the limit passes.

**State of the skeleton** (until branch 16 builds the real job). The job does not call the
registry. It writes the status file in the layout above with all eight builds as `failed`,
`failure_code` `not_implemented`, and `timed_out` false, so that nothing is reported as live:
the banner reads `0 of 8 live (failed: ...)`. It takes the eight builds from
`deploy/keycloak/demo-users.yaml` (`standing_builds`), because `generated/policy/data.json` is
still a placeholder (`{"ifp": {}}`) until branch 07 writes it.

---

## 6. `welcome`

### Purpose

The last container. It waits until a person can really use the platform, then prints, once, the
addresses, the demo logins, which views were built and which model routes are on.

### Runs as

Network `welcome` (members: `edge`, `welcome`); volumes `eu-status` at `/status/eu` and
`us-status` at `/status/us`, both read-only; 64 MiB; uid 10001. The image holds
`deploy/keycloak/demo-users.yaml` (the one source of the demo users),
`deploy/keycloak/realm-ifp.json` (the realm file Keycloak imports; the user names, passwords,
job roles and cells of the table are read from it and must agree with `demo-users.yaml`) and
`generated/policy/data.json` (labels of the wall scopes). Waits for every job of both cells and
every global job, the two build-order jobs `python-base` and `agent-runtime` included
(completed), `edge` and both `api-door` containers (healthy), so that every one-shot job has a
dependant. Calls `edge` only, without a
credential.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `WELCOME_PROBE_EU` | string | `http://edge:8080/api/readyz` | readiness of the EU portal, through the front door |
| `WELCOME_PROBE_US` | string | `http://edge:8081/api/readyz` | the same for US |
| `WELCOME_PROBE_SIGNIN` | string | `http://edge:8082/realms/ifp/.well-known/openid-configuration` | the sign-in pages |
| `WELCOME_TIMEOUT_SECONDS` | integer | `1200` | how long to poll (20 minutes) |
| `WELCOME_HOSTED_ROUTE` | string | empty | `on` when `ANTHROPIC_API_KEY` is set on the host (Compose fills it with `${ANTHROPIC_API_KEY:+on}`); the key itself never reaches this container |
| `WELCOME_POLL_SECONDS` | integer | `5` | pause between polls |
| `WELCOME_LOCAL_ROUTE` | string | `llama` | the backend of the gateways' local route as the stack was started: `llama` or `stub` (Compose fills it with `${IFP_LOCAL_ROUTE:-llama}`, the value the gateways get as `LOCAL_ROUTE`) |

### What a run does

1. Poll the three probes every `WELCOME_POLL_SECONDS`. A probe is passed when it answers with
   status 200. Stop when all three have passed, or after `WELCOME_TIMEOUT_SECONDS`.
2. Read `/status/eu/first-builds.json` and `/status/us/first-builds.json`.
3. Print the banner in one write to stdout, then exit.

### What it prints

The layout is fixed by `demo-world.md`, section 9. Plain text, at most 100 characters per line,
no colour codes:

```
==========================================================================================
 Investment federated platform - DEMO. Synthetic data only. These are demo logins.
==========================================================================================
 Open:   EU portal   http://localhost:8080
         US portal   http://localhost:8081
         Sign-in     http://localhost:8082   (you are sent there automatically)
 Other internal systems:  EU http://localhost:8090   US http://localhost:8091

 Model routes:  local model: ready    hosted model: not configured (set ANTHROPIC_API_KEY)

 Views built:   EU 8 of 8 live    US 8 of 8 live

 USER             PASSWORD              ROLE                CELLS   WORKING CONTEXTS
 rita.research    demo-rita.research    research-analyst    EU      Public (EU);
                                                                    Restricted list RL-EU-01 (EU)
 ...one line per demo user, in the order of the source file...

 Passwords are fixed demo values. Do not put real data into this system.
 To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".
==========================================================================================
```

How each variable part is made:

| Part | Rule |
|---|---|
| Addresses | fixed text. The host ports are fixed by `topology.yaml` |
| `local model:` | from the check `local_model` in the body of each portal probe's last answer (`/api/readyz` answers `{"status": ..., "checks": {...}}` with status 200 or 503; `api/portal.md`, 7.1). `ready` if the check is true in both cells; `not ready (<CELL>)` naming each cell where it is false or where the probe gave no answer. The check tells whether the gateway's local route can answer (`api/ask-service.md`, 5.8); it does not make the portal itself not ready. With `WELCOME_LOCAL_ROUTE=stub` the answers come from the gateways' stand-in, not from a model, and the text says so: `stub (IFP_LOCAL_ROUTE=stub)` instead of `ready`, `stub, not ready (<CELL>)` instead of `not ready (<CELL>)` |
| `hosted model:` | `configured` if `WELCOME_HOSTED_ROUTE` is `on`; otherwise `not configured (set ANTHROPIC_API_KEY)` |
| `Views built:` per cell | from the status file: `<CELL> <live> of <total> live`. With failed builds: ` (failed: <agent> <scope>, ...)`, for example `EU 7 of 8 live (failed: risk m002)`. With pending builds: ` (still building: <agent> <scope>, ...)`. Status file missing or not valid JSON: `<CELL> unknown` |
| User table | one line per user of `deploy/keycloak/demo-users.yaml`: user name; password `demo-<user name>`; job role (`none` if the user has none); cells (`EU`, `US`, `EU, US` or `-`); the labels of the user's working contexts separated by `; ` (`-` if none). Each column is as wide as its longest value plus two spaces. Working contexts that do not fit in 100 characters are continued on the next line under the last column, broken after a `;`; a label is never cut |
| Long lines | `Model routes:` and `Views built:` stand on one line when that fits in 100 characters. Otherwise each text (each route, each cell) gets its own line under the label's column, and a text that is still too long is continued at a comma, three characters further in. Nothing is cut and nothing is left out |
| Timeout | if a probe did not pass in time, the banner is still printed, with a first line before the top rule: `WARNING: not ready after 20 minutes: <door>, <door>` where `<door>` is `EU portal`, `US portal` or `Sign-in`. The number of minutes is `WELCOME_TIMEOUT_SECONDS / 60` |

It prints nothing else to stdout: no log lines before or after the banner (its JSON log lines
go to stderr), so the banner stays readable at the end of `docker compose up`.

### Exit codes

0 whenever the banner was printed, also after a timeout. Nothing waits for `welcome`.

The one other code is 1, for a setting that cannot be read (for example
`WELCOME_TIMEOUT_SECONDS=soon`): one plain line on stderr, no banner. The Compose files never
cause this; it tells a developer who starts the image by hand what is wrong.

---

## 7. `steward-loader-ro-<cell>` and `steward-loader-allwalls-<cell>` (from branch 46)

### Purpose

Drawing 07, steward route: stewards ask free-form read-only Cypher of two steward copies of the
record, each copy loaded into one of two instances (`a` and `b`, active and standby; the
instances and their supervisor in steward mode: `api/neo4j-supervisor.md`). A loader reads the
record's current slice with **one** database role and writes one copy into **one** volume. Two
loaders, so that no container holds both credentials or can write the all-walls copy where data
stewards read (review of revision 5, M5).

| Loader | Reads as | Writes | Read by |
|---|---|---|---|
| `steward-loader-ro-<cell>` | `steward_ro` (rows behind no wall, no quarantine) | `<cell>-steward-ro-copy` | `neo4j-steward-a-<cell>` (sub-path `a/`), `neo4j-steward-b-<cell>` (`b/`) |
| `steward-loader-allwalls-<cell>` | `steward_allwalls` (every row and `stw.rejected_record`) | `<cell>-steward-allwalls-copy` | `neo4j-steward-allwalls-a-<cell>` (`a/`), `neo4j-steward-allwalls-b-<cell>` (`b/`) |

They replace allowed calls 55 and 56 (the steward Ontop endpoints reading the record, until branch 54) by allowed calls 109 and 110 (`topology.md`, section 6), from branch 53 in the
default start.

### Runs as

Job (exits; restart `no`). Network `<cell>-record-steward` only (members: `record-db-<cell>`
and the two loaders from branch 53). Its own copy volume at `/copy` (read-write); no other
volume, no key (it calls no in-house service). 256 MiB*; uid 10001; read-only root, `/tmp` a
memory file system. Waits for `volumes-init-<cell>` completed, `record-db-<cell>` healthy and
`ingest-batch-<cell>` completed. Profile `steward-neo4j` from branch 46 (with the four steward
instances, so the default start does not grow before the switch); default start from branch 53.

### Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=steward-loader-ro` or `steward-loader-allwalls` |
| `STEWARD_COPY_ROLE` | string | required | `steward_ro` or `steward_allwalls`: the role this loader expects; it goes with `IFP_SERVICE` (`-ro` with `steward_ro`), else exit 2 |
| `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` | | required, `5432`, `record` | |
| `RECORD_DB_USER` | string | required | the role it signs in as (`steward_ro` or `steward_allwalls`) |
| `IFP_PW_STEWARD_RO` or `IFP_PW_STEWARD_ALLWALLS` | string | required | the one password of its role; the other is not set in this container |
| `COPY_DIR` | string | `/copy` | the copy volume |

### What a run does

1. Connect to `record-db` as its role (first connection retried for at least 60 s), open one
   read-only transaction, isolation `REPEATABLE READ`, and read `SELECT current_user`. The
   **load stamp** records that value, never the setting: it is the role whose row-level security
   really applied (review of revision 6, R4). If it is not `STEWARD_COPY_ROLE` the loader writes
   nothing and exits 2 (a wiring fault); the instance's own check is the barrier behind it.
2. Read the source stamp: the largest `recorded_at`, and the `batch_id` of that row, over every
   `stw` view its role may read (`data-model.md`, 2.9; for `steward_allwalls` this includes
   `stw.rejected_record`). No new view is needed: both roles may read these columns.
3. Read `stamp.json` of `a/copy/` and `b/copy/`. If the newer of the two has the same source
   stamp and was loaded today (UTC), there is nothing to do: exit 0 (a second `docker compose
   up` changes nothing). The date rule is there because the views are a current slice
   (`:as_of = current_date`): a copy freezes the slice at its load, and every steward answer
   shows the load time.
4. Otherwise choose the target: the sub-path without a copy, else the one whose copy is older.
   That is the standby: `steward-query` sends new queries to the ready instance with the newer
   load stamp, so the older instance has none but those still running.
5. Write the copy into `<target>/copy.tmp/`: one CSV file per class view (nodes) and per relation
   view (relationships), every row of the current slice with its columns (walls, residency,
   valid_from, valid_to, known_at, source included), sorted by id (relationships by start id,
   end id, id), decimals as scaled integers (scales from `generated/graph/label_map.json`); the
   `steward_allwalls` copy also writes the quarantine rows as nodes `:RejectedRecord`. Then
   `stamp.json`: `{ "version": 1, "role": "<current_user>", "loaded_at": "<the transaction's
   start, UTC>", "batch": "<batch_id of step 2>", "recorded_up_to": "<the largest recorded_at of step 2>",
   "row_counts": { ... } }`, written last.
6. Rename `<target>/copy/` away, rename `copy.tmp/` to `copy/`, delete the old folder. Files
   owner 10001, mode `0440`.

The instance that mounts the target sees a new `stamp.json`, lets its running queries end
(state `draining`, at most the transaction timeout), imports the copy with one thread, starts
read-only and checks that its `:LoadStamp` equals `stamp.json` and that `role` is its own
`STEWARD_COPY_ROLE`; a copy stamped with the other role is refused (state `failed`) and the
instance keeps no data from it (`api/neo4j-supervisor.md`).

**Triggered by each ingest batch.** Every run of `ingest-batch-<cell>` is followed by both
loaders through Compose (`depends_on: ingest-batch-<cell>: completed`): at every start, and when
a person runs a batch again: `docker compose up ingest-batch-<cell> steward-loader-ro-<cell>
steward-loader-allwalls-<cell>` reloads the standby copies, and `steward-query` moves to them
once they are ready (`api/ingest.md`, "The steward reload trigger"). Nothing runs on a timer.

The copies hold what the steward views hold. The `steward_ro` copy holds no walled row and no
quarantine row (barrier suite parts 4 and 5 search both copy volumes and the four data volumes).
A copy stays on its volume until the next load into that sub-path replaces it.

### Exit codes

Always 0, also when the record cannot be read in time (it then logs `copy_failed` and leaves
both copies as they were), so that `welcome` is never held back by the steward route. Exit 2 for
bad settings (a role that does not go with `IFP_SERVICE`, a missing password, a missing
`/copy/a` or `/copy/b`) and for a `current_user` that is not `STEWARD_COPY_ROLE` (step 1). A failed run leaves no `copy.tmp/` behind at the next run (it is deleted
first).

Known limit: if the instance with the newer copy has failed to load, the loader still writes into
the older sub-path, so both instances may be loading at once; `steward-query` then answers 503
`steward_copy_unavailable` until one is ready (`api/query-api.md`).

---

## Test plan

Each job has unit tests in its own folder, run with `docker build --target test`.

`preflight`:

| # | Case | Expected |
|---|---|---|
| 1 | 47 GB memory, 112 GB disk (values injected) | the one-line OK text; exit 0 |
| 2 | 15.6 GB memory | the memory warning with the two numbers; exit 0 |
| 3 | 12 GB disk | the disk warning; exit 0 |
| 4 | `/proc/meminfo` unreadable | "could not read"; exit 0 |
| 4a | from branch 44: 62.7 GB memory; 84 GB; 4 processors | the warning names 81 GB; OK; the processor warning; exit 0 each |

`volumes-init`:

| # | Case | Expected |
|---|---|---|
| 5 | scope `cell` on empty volumes | every folder of section 2 exists, owner 10001:10001, the stated modes; ten slot folders |
| 6 | run again with files present | files untouched; exit 0 |
| 7 | scope `global` | `llm/` and `embedding/` under the models volume |
| 8 | unknown scope | exit 2 |
| 9 | after the job, a container running as uid 10001 | can write into its own key folder, its slot folder, the status folder |
| 9a | from branch 44 and 46: scope `cell` | ten `neo4j-slot-<nn>/` folders; `a/` and `b/` in both copy volumes |

`keys-init`:

| # | Case | Expected |
|---|---|---|
| 10 | empty volume | every file of `tokens.md` 1.4; private `0400`, public `0444`; `keys.json` lists every public key with the right `kid` |
| 11 | run again | no file changes (same bytes, same modification time); exit 0 |
| 12 | each key pair | a signature made with the private file verifies with the public file |
| 13 | question-hash key | identical in `ask-service` and `llm-gateway` folders |
| 14 | the two cells | share no key value |
| 15 | system with `public_key.pem` | its public key is copied; no private key is made for it |
| 16 | public key present, private key missing (not a system) | exit 1; nothing written |
| 17 | verify-only services | no private folder content for `ontop-slot-*`, `ontop-steward*` (until branch 54), `neo4j-slot-*`, `neo4j-steward*`, `steward-loader-*`, `audit-anchor` |
| 18 | log output | no key material |

`model-fetch` (against a local stub of the download host):

| # | Case | Expected |
|---|---|---|
| 19 | empty volume | all files at their targets; `checksums.json` and `.complete` written last |
| 20 | run again | no request is made; exit 0 |
| 21 | connection cut half-way | the next try continues with `Range`; final checksum matches |
| 22 | stub serves other bytes | `.part` deleted; exit 2; no file under a final name; no `.complete` |
| 23 | host unreachable | exit 1 with the plain message; finished files kept |
| 24 | request headers | no token, no cookie; URL uses the pinned revision, not a branch |
| 25 | `pins.json` changed after a complete run | the changed file is fetched again; `.complete` rewritten |

`first-builds` (against a stub registry):

| # | Case | Expected |
|---|---|---|
| 26 | eight builds go live | status file: 8 `live`, `complete: true`, `timed_out: false`; exit 0 |
| 27 | one request `failed`, one `refused` | both `failed` with their codes; exit 0 |
| 28 | builds never finish | after the time limit: `pending`, `timed_out: true`; exit 0 |
| 29 | live builds exist already | nothing queued (`existing: true`); all `live` |
| 30 | registry down for the whole time | all `pending`, `timed_out: true`; exit 0 |
| 31 | file writes | the file is valid JSON at every moment (rename only); it holds no business content |
| 32 | calls | only `registry-api`, each with a fresh assertion of identity `first-builds` |
| 32a | from branch 44: a projection with engine `both`; with engine `neo4j` | the request is `live` only once the registry says `done`; the status file and the banner count it like any other |

The steward loaders (against a PostgreSQL test container with the record's steward roles and
views; the full plan is `docs/test-plans/steward-loader.md`, STL ids):

| # | Case | Expected |
|---|---|---|
| 40 | first run on empty copy volumes | the copy in `a/copy/`, `stamp.json` last, `role` = `current_user`; `b/` empty |
| 41 | run again, nothing new | nothing written; exit 0 |
| 42 | a new batch (a row with a later `recorded_at`); then another | the copy in `b/`; then in `a/` again (the older) |
| 43 | `steward-loader-ro` wired with `RECORD_DB_USER=steward_allwalls` and that role's password | `current_user` is `steward_allwalls`: nothing written, exit 2. (A copy stamped `steward_allwalls` placed by hand in the `steward_ro` volume is refused by the instance: STL case) |
| 44 | **barrier**: the `steward_ro` copy | holds no row with a wall and no quarantine row; no wall marker of the seed data |
| 45 | `IFP_SERVICE=steward-loader-ro` with `STEWARD_COPY_ROLE=steward_allwalls` | exit 2 |
| 46 | `record-db` down for the whole run | exit 0, `copy_failed` logged, both copies unchanged |
| 47 | logs | no row value, no password |

`welcome` (against a stub door):

| # | Case | Expected |
|---|---|---|
| 33 | all probes pass, both status files complete | the banner of `demo-world.md` section 9, byte for byte with the demo users; exit 0 |
| 34 | no line longer than 100 characters; 16 user lines in file order | yes |
| 35 | `WELCOME_HOSTED_ROUTE=on` | `hosted model: configured` |
| 35a | `WELCOME_LOCAL_ROUTE=stub` | `local model: stub (IFP_LOCAL_ROUTE=stub)`; the hosted route on its own line under the column (the one line would pass 100 characters) |
| 36 | EU status has one failed build | `EU 7 of 8 live (failed: risk m002)` |
| 37 | US status file missing | `US unknown` |
| 38 | a probe never passes | banner printed after the time limit with the `WARNING: not ready after 20 minutes: ...` first line; exit 0 |
| 39 | stdout | holds the banner and nothing else |

Cross-service (in `tests/`): after `docker compose up --build` on empty volumes every job of
this file has exit code 0; after a second `docker compose up` no key file, model file or landing
file has changed.

## Choices made here

- `preflight` reads `/proc/meminfo` and the free space of its own root file system; both are
  what Docker has, not what the host has.
- `volumes-init` gets three capabilities and nothing else; it sets owner and mode on folders
  only.
- The list of identities is one generated file, `deploy/compose/identities.json`, used by
  `volumes-init` and `keys-init`.
- `keys-init` derives a missing public file from an existing private key, copies a missing
  second question-hash key, and stops on anything else that is inconsistent.
- `model-fetch` pins a revision and per-file SHA-256 in `pins.json`. It fetches the ONNX form of the embedding model (what the CPU
  image of the server runs). Files are downloaded under a `.part` name and renamed only after
  the checksum matches.
- `model-fetch` exits non-zero on failure (and so stops the model containers), because starting
  with a missing or unverified model would fail later with a less clear message.
- `first-builds` sends `only_if_no_live_build` with `rebuild_if_older_than_seconds` 302400
  (84 hours): a restart rebuilds only views older than that. It reports `pending` for builds
  still running at the time limit; the limit changes the banner only.
- `welcome` cannot reach the model gateway. It reports the local model from the check
  `local_model` of the portals' readiness answers, which the portal takes from `ask-service` and
  `ask-service` from the gateway.
- The committed `pins.json` holds real values, written by `tools/pin_models.py`.
- `welcome` prints the banner on stdout and its log lines on stderr.
- Wording for cases the banner text leaves open: `hosted model: configured`,
  `(still building: ...)`, `<CELL> unknown`.
- The banner names a failed build; its reason (the `failure_code` of the status file) is in
  the `banner` log line on stderr (`failed_builds`), so the banner keeps its fixed layout.
- (Branch 41, drawing 07) `preflight` warns below the accepted host figure from branch 44 (81 GB
  during the migration, 73 GB from branch 54) and below 5 processors (no disjoint processor sets
  for the Neo4j slots and `local-llm`).
- (Branch 41) The two steward loaders are Compose jobs, one role and one volume each, run after
  every `ingest-batch` through `depends_on`; they need no key, write into the older instance's
  sub-path, stamp `current_user`, and always exit 0 (apart from bad settings), like
  `first-builds`. Jobs are not counted in the memory budget, so they do not change the accepted
  ceiling.
- (Branch 41) `first-builds` does not know engines; a request is `done` when its build is live in
  every pool its projection publishes to.
- With `IFP_LOCAL_ROUTE=stub` the banner says `local model: stub (IFP_LOCAL_ROUTE=stub)`: the
  readiness check cannot tell a stand-in from a model, so `welcome` is told the route by
  Compose (`WELCOME_LOCAL_ROUTE`), as it is told whether the hosted route is on.
