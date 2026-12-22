# Test plan - embedding model

| | |
|---|---|
| Element | `embedding-<cell>`: turns text into vectors (lists of numbers used for "find similar"). Hugging Face text-embeddings-inference, CPU image `cpu-1.10`, model `BAAI/bge-small-en-v1.5` (0.12 GB, MIT, 384 dimensions) |
| Folder | declared in the cell Compose template; the files are fetched by `model-fetch` |
| Design | sections 2.5, 5.3 (Embeddings), 7.2; fix H6, E3 |
| Enforcement | none itself. One shared model, so that a build and a later search always match |

**Tailored embeddings** in this build means: each agent's own chunk text (what is cut, how, with which
fields) over this one shared model. A model per agent is left out (`docs/design/left-out.md`).

## What it must do

1. Start from the shared, read-only `models` volume, with no download at start.
2. Return, for a text, a vector of 384 numbers; the same text always gives the same vector.
3. Serve only the builder, the query API instances that search, and `ask-service` (routing).
4. Report healthy when the model is loaded.
5. Have its model name recorded in every build's manifest.

## What it must refuse

- Any caller not on its network: agents, the portal, the gateway, the other cell.
- Any route to the internet.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| EMB-01 | L3 | Start with the fetched files and no internet | Healthy; no download is attempted | fix H6 |
| EMB-02 | L3 | Embed one sentence | 384 numbers | brief, models |
| EMB-03 | L3 | Embed the same sentence twice; in a batch and alone | The same vector each time (within a tiny tolerance) | build and search must match |
| EMB-04 | L3 | Embed two near-identical sentences and one unrelated | The near-identical pair is closer than the unrelated one | sanity |
| EMB-05 | L3 | Embed a text longer than the model's limit | The text is cut at 512 tokens and a vector comes back (`truncate: true` is always sent; `docs/contracts/api/embedding.md`). With `truncate: false` the answer is 422 `Validation`, a caller error that is never retried - the builder's chunker never sends one | design 2.6 |
| EMB-06 | L3 | Build a `chunk` table with these vectors; search with a query embedded the same way | The expected chunk is first | drawing 01 step 4 |
| EMB-07 | L3 | The manifest of a build | Names this model; a search against a build whose manifest names another model is refused | fix E3 |
| EMB-08 | L4 | From an agent, the portal, `llm-gateway`, the other cell: connect to `embedding-eu` | No route | design 5.3, 7.2 |
| EMB-09 | L4 | From `embedding-eu`: resolve an internet host | No route | design 7.2 |
| EMB-10 | L4 | The containers on the embed network | `embedding`, `query-api`, `systems-query`, `ask-service`, `projection-builder` | design 7.2 |
| EMB-11 | L4 | Two agents' builds over the same documents | Different chunk texts, same model name | tailored embeddings |
| EMB-12 | L4 | Routing: `ask-service` embeds a question and compares it with the agents' test questions | The nearest agent is the expected one for each contract's own test questions | owner's answer on routing |
| EMB-13 | L4 | Memory and time to embed the demo data during first builds | Recorded in `docs/runbook.md` | shape 8 |
| EMB-14 | L4 | Health check command in the Compose files | Works in this image (it may lack common tools; the check is fixed by its branch*) | fix H3 |

## Test data

- A few sentences; the demo documents (research notes, news items).

## How to run

```
docker compose up --build -d embedding-eu
docker compose --profile test run --rm slim-tests -k embedding
```
