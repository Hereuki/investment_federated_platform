# embedding: the embedding server as the platform uses it

Terms used here:

- **Embedding**: a list of numbers (a vector) that stands for the meaning of a text. Texts with
  similar meaning get vectors that point in similar directions.
- **Embedding model**: the program that turns text into such a vector. This platform uses one,
  `BAAI/bge-small-en-v1.5`: 384 numbers per text, English, MIT licence.
- **Token**: the unit a model reads; roughly three quarters of a word. This model reads at most
  512 tokens of one text.
- **Normalised**: scaled to length 1, so that "cosine similarity" is a plain dot product.

## 1. Purpose

`embedding-<cell>` turns text into 384-number vectors. The projection builder uses it for the
text chunks of a build, the query API for the text of a search, and the ask service for routing
a question to an agent. Because all three use the same server and model, vectors made at build
time and at question time always match. It is a third-party program
(Hugging Face Text Embeddings Inference); this file states only the part of its API we use.
It stores nothing and knows nothing about walls: what may be embedded is decided by its callers.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `embedding-<cell>` |
| Image | `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10`, used as it is |
| Command | `--model-id /models/embedding/bge-small-en-v1.5 --hostname 0.0.0.0 --port 8000` |
| Environment | `HF_HUB_OFFLINE=1` (it never downloads anything) |
| Volume | `models` at `/models`, read-only (filled once by `model-fetch`, `api/jobs.md`) |
| Network | `<cell>-embed` only. Internal: no route to the internet |
| Waits for | `model-fetch` completed |
| Memory limit | 768 MiB (measured: 330 MiB idle; up to 640 MiB with four callers sending batches of 32 long texts at once) |
| Hardening | runs as uid 10001 (the image's own user is root), read-only root, `/tmp` on a memory file system, no capability, no new privileges (`topology.yaml`, the image's entry; tried on the running stack) |
| Health check | `GET /health` answers 200. The image has no curl or wget, so the check is run by `bash` with built-in commands only: `["CMD", "bash", "-c", ...]` opens `/dev/tcp/127.0.0.1/8000`, sends the request and reads the status line (`topology.yaml`, `healthchecks.tei`). It must be `bash` by name: `/bin/sh` of the image does not know `/dev/tcp`. Start period 300 s, then every 30 seconds (`topology.md`, 5.5). Confirmed on the pinned image: `bash` exists, and the container becomes healthy (skeleton test "all healthy") |

Who may call it (`topology.yaml`, `allowed_calls`): `projection-builder` (embed chunks),
`query-api` (embed the search text), `ask-service` (routing similarity). These three and the
server are the only members of `<cell>-embed`.

**Credential: none.** The server cannot check a service assertion; callers send none. Its
protection is the network: only the three callers can reach it. It does not follow the in-house
conventions (`/healthz`, `/v1/` paths, the error shape).

## 3. Settings

The container has no setting besides its command line and `HF_HUB_OFFLINE`. Callers use:

| Variable (in the caller) | Value | Meaning |
|---|---|---|
| `EMBEDDING_URL` | `http://embedding-<cell>:8000` | base address |

Fixed values every caller must use (they are part of this contract, not settings):

| Item | Value |
|---|---|
| Model name, written into every build manifest | `BAAI/bge-small-en-v1.5` |
| Dimensions | 384 (`chunk.embedding vector(384)`) |
| `normalize` | `true` |
| `truncate` | `true` (a text longer than 512 tokens is cut at the end, not refused) |
| Text prefix | none, neither for chunks nor for search text |
| Batch size | at most 32 texts per call |
| Distance | cosine (`vector_cosine_ops` in the index, operator `<=>` in a search) |

## 4. API (the part we use)

### 4.1 `POST /embed`

Request, `Content-Type: application/json`:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `inputs` | string or array of strings | yes | the texts; we always send an array of 1 to 32 non-empty strings |
| `normalize` | boolean | yes (we always send it) | `true` |
| `truncate` | boolean | yes (we always send it) | `true` |

Response `200`: a JSON array with one entry per input, in input order; each entry is an array
of 384 floating-point numbers.

Example:

```json
{ "inputs": ["Aurora Global Equity Fund holds Cobalt Semiconductors Inc: weight 4.5 percent, quantity 12500.",
             "Which suppliers does Halcyon Robotics AG depend on?"],
  "normalize": true, "truncate": true }
```

```json
[ [0.0132, -0.0518, 0.0274, "... 384 numbers in all ..."],
  [-0.0241, 0.0093, 0.0610, "... 384 numbers in all ..."] ]
```

(The strings in the example stand for the remaining numbers; a real answer holds numbers only.)

Errors. For a request it could read, the server answers with its own body,
`{ "error": "<text>", "error_type": "<type>" }`. The first five rows were measured on the
running image (version 1.10.1); the last four are from the server's documentation and were not
provoked.

| Status | `error_type` | When | Measured | What the caller does |
|---|---|---|---|---|
| 422 | `Validation` | more than 32 inputs in one call (`batch size 33 > maximum allowed batch size 32`) | yes | **caller error**; never retried |
| 422 | `Validation` | a text longer than 512 tokens with `truncate: false` (we never send that) | yes | **caller error**; never retried |
| 400 | `Empty` | no text: an empty array, an empty string, or an array in which one string is empty (`inputs cannot be empty`) | yes | **caller error**; never retried |
| 422 | none: the body is plain text, not JSON | the JSON has the wrong shape: `inputs` is missing or is not a string or an array of strings | yes | **caller error**; never retried |
| 400 | none: the body is plain text, not JSON | the body is not JSON | yes | **caller error**; never retried |
| 422 | `Tokenizer` | the text cannot be tokenised | no | failure of that text; never retried |
| 429 | `Overloaded` | too many requests waiting | no | wait 1 second, try again, at most 3 times |
| 500 | `Backend` | the model failed | no | failure |
| 503 | `Unhealthy` | the model is not loaded | no | failure |

**The rule for callers.** Read the status code only; the body of an error may be JSON or plain
text and is never parsed.

| Status | Class | Caller |
|---|---|---|
| 200 | success | checks the vectors (section 5) |
| 429 | busy | the one retry rule above |
| any other 4xx (400, 413, 422, ...) | **caller error**: the caller sent something this contract forbids | never retried. It is a defect of the caller, logged with level `error` and event `embedding_caller_error` (status code and counts only, no text). To the caller's own caller it looks like any other embedding failure (section 5) |
| 5xx, no answer, time limit | server failure | as section 5 says for each caller |

The server does not answer 413 for too many inputs (an earlier version of this contract said
so). A caller must still treat 413 as a caller error: it is a 4xx.

The server's error text is never passed on to a person or a model.

### 4.2 `GET /health`

`200` with an empty body once the model is loaded. Used by Docker and by callers' `/readyz`.

### 4.3 `GET /info`

`200` with a JSON object describing the loaded model. Callers read three fields:

```json
{ "model_id": "/models/embedding/bge-small-en-v1.5", "max_input_length": 512, "max_client_batch_size": 32 }
```

(The real answer has more fields; they are ignored.) `projection-builder` reads it at start and
refuses to build if `max_client_batch_size` is smaller than its batch size.

Measured on the running image: `max_input_length` 512, `max_client_batch_size` 32,
`max_batch_requests` 8, `version` 1.10.1. At start the server logs two warnings that are
harmless: the model folder holds no `sentence_bert_config.json` (the input length of 512 is
taken from the model's own configuration), and the backend runs at most 8 texts at a time
(a batch of 32 is accepted and worked through in parts).

No other path of the server is used. In particular the platform does not use its OpenAI-style
path, its re-ranking or its sparse-embedding paths.

## 5. What each caller must do

| Caller | Rule |
|---|---|
| all | time limit 10 seconds per call; check that the answer has one vector per input and that every vector has exactly 384 numbers; a wrong length is a failure, never stored or used |
| all | never log the text or the vector; log counts and durations only |
| `projection-builder` | embeds only chunk texts of rows it selected for the build's wall scope. On a server failure (5xx, no answer, time limit, or still 429 after the retries of 4.1) the build is dropped and tried again; after three tries it fails with `dependency_unavailable`. A caller error (4.1) is not tried again, because the same request would be refused again: the build fails at once, with the same code `dependency_unavailable`. A wrong vector length fails the build: `embedding_dimension_mismatch` |
| `query-api` | embeds the search text of `semantic_search` after the policy decision and after the `query.opened` audit event. On failure: 503 `embedding_unavailable`, never an empty result |
| `ask-service` | embeds the question and the example questions for routing. On failure it falls back as its own contract says; it never sends the text anywhere else |

Writing a vector into PostgreSQL: the text form `[0.0132,-0.0518,...]` cast to `vector(384)`.

## 6. Audit, data, failure behaviour

The server writes no audit event and has no table. The text it receives stays in memory for
the length of the call.

| Failure | Behaviour |
|---|---|
| model files missing or `/models/.complete` absent | `model-fetch` did not finish, so the container does not start (Compose waits for the job) |
| the server is down | builder: builds fail after their tries, live builds keep answering graph questions; query API: `semantic_search` answers 503 `embedding_unavailable`; ask service: routing falls back |
| out of memory | the container is restarted by Compose (`restart: unless-stopped`) |

## 7. Test plan

There is no test suite for the third-party server itself. These cases belong to the callers'
suites (with a stub server) and to the cross-service tests in `tests/` (with the real one):

| # | Case | Expected |
|---|---|---|
| 1 | real server, two texts | two vectors of 384 numbers; each has length 1 within 0.001 |
| 2 | the same text twice, in two calls | the same vector (the build and the search agree) |
| 3 | a text of 5,000 words | accepted (cut), one vector |
| 4 | 33 inputs in one call | 422 `Validation`; the builder never sends more than 32 |
| 4a | an empty array; an array holding one empty string | 400 `Empty` |
| 4b | stub answering 400, 413 or 422 once | the caller does not try again; one log line `embedding_caller_error` without text. Builder: the build fails at once with `dependency_unavailable`, and the stub saw one call. Query API: 503 `embedding_unavailable` |
| 5 | stub answering vectors of 383 numbers | builder: `embedding_dimension_mismatch`; query API: 503 `embedding_unavailable` |
| 6 | stub answering 429 twice, then 200 | the caller succeeds on the third try |
| 7 | server stopped | query API: 503 `embedding_unavailable`; builder: `dependency_unavailable` after three tries |
| 8 | **barrier**: network | a container that is not `projection-builder`, `query-api` or `ask-service` (for example an agent) cannot resolve or reach `embedding-<cell>` |
| 9 | **barrier**: no egress | the server cannot open a connection to the internet (`HF_HUB_OFFLINE=1` and an internal network) |
| 10 | logs of the three callers | no text and no vector |
| 11 | relevance, on the demo data | the search text "Halcyon Robotics suppliers" returns a chunk about `ISS-GL-0042` among the first five in scope `eu-public` (before the restriction of case P5) |

## Choices made here

- No text prefix on either side. The model allows an instruction prefix for search text; using
  none keeps build time and question time identical and is enough for the demo's short texts.
- `truncate: true`: a long text is cut, not refused.
- Batches of at most 32, the server's default limit per call; the limit is checked through
  `/info` at the builder's start.
- The caller checks the vector length on every answer.
- The status codes were measured on the running image where a request could provoke them
  (the 422 and 400 rows); the others are those of the server's documentation for the 1.x line.
- Callers act on the status code alone: 200, 429 (retry), any other 4xx (caller error, never
  retried), everything else (server failure).
- "Never retried" also holds one level up: the builder does not start a build again after a
  caller error. A build is tried again only after a server failure.
- The 503 code of the query API is `embedding_unavailable` (the general rule of `README.md`,
  4.4, for a callee that cannot be reached).
