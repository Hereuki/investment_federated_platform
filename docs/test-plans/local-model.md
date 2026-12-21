# Test plan - local language model

| | |
|---|---|
| Element | `local-llm-<cell>`: a small open-source language model served on the processor inside each cell. llama.cpp server (image pinned by fingerprint) with the model file `Qwen3-4B-Q4_K_M.gguf` (2.33 GB, Apache-2.0) |
| Folder | declared in the cell Compose template; the file is fetched by `model-fetch` |
| Design | sections 2.8, 5.1, 5.3, 7.9; decisions D4, Q6; fix H6; risk 3 |
| Enforcement | none itself; it is the **only** route allowed for walled or resident data |

## What it must do

1. Start from the shared, read-only `models` volume; one container per cell, both reading the same file.
2. Offer the OpenAI-compatible chat endpoint with tool calling (`--jinja`), thinking mode off.
3. Answer only the gateway: it is on the cell's `llm-local` network and nowhere else.
4. Report healthy when the model is loaded.
5. With the runtime in `guided` mode: write an answer with numbered citations from the envelopes it is given.
6. Stay within its memory limit.

## What it must refuse / cannot do

- Any route to the internet, to a database or to another cell.
- Start with a model file whose checksum is wrong (the fetch job refuses first; see
  [job-model-fetch.md](job-model-fetch.md)).
- It is not expected to plan tool calls reliably: that is why `guided` mode is the default with it.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| LLC-01 | L3 | Start the container with the fetched file | Healthy; the health check turns healthy only after the model is loaded | fix H3 |
| LLC-02 | L3 | A plain chat request from the gateway's network | An answer in the OpenAI-compatible shape | shape 5 |
| LLC-03 | L3 | A chat request with one tool defined and a prompt that needs it | A well-formed tool call, or a plain answer; never a malformed response. The rate of well-formed tool calls over the contracts' test questions is **recorded**, not gated* | risk 3 |
| LLC-04 | L3 | "Write the answer" requests built from the envelopes of the Risk test questions (`guided` mode) | Every figure in the answer appears in the envelopes; citations point at existing facts. The pass rate is recorded and must reach the mark the owner sets* | decision D4 |
| LLC-05 | L3 | Measure the time to answer the slice question on the processor | The time is recorded in `docs/runbook.md` against the owner's pass mark* | section 11 item 10 |
| LLC-06 | L3 | Thinking mode | Off: responses carry no reasoning block | brief, models |
| LLC-07 | L4 | From `local-llm-eu`: resolve an internet host, `serving-db-eu`, `local-llm-us` | No route | decision Q6 |
| LLC-08 | L4 | From anything but the gateway: connect to `local-llm-eu` | No route | design 7.2 |
| LLC-09 | L4 | Both cells' containers | Read the same file on the same read-only volume; neither can write to it | fix H6 |
| LLC-10 | L4 | Memory during ten questions in a row | Stays under the container's limit; the figure is recorded | fix H5 |
| LLC-11 | L4 | Stop `local-llm-eu`; ask a walled question in the EU | Refused "no model is permitted for this data in this region"; nothing goes to the hosted route | decision Q6 |
| LLC-12 | L4 | `LOCAL_ROUTE=stub`: start the stack | The gateway uses the stub; the container may be absent or idle and nothing waits for it | shape 5 |
| LLC-13 | L4 | The image reference in the Compose files | Pinned by fingerprint, not by a moving tag | conventions |
| LLC-14 | L4 | A walled EU question with the default route | The receipt says "local model, inside the EU cell" and names the model file | fix F2 |

## Test data

- The contracts' test questions and their envelopes.

## How to run

```
docker compose up --build -d local-llm-eu
docker compose --profile test run --rm wall-tests -k local_model
```

LLC-03 to LLC-05 and LLC-10 are measurements: they run in the final clean-state run and their results go to
`docs/runbook.md`. Nothing about this model's speed or quality has been measured yet*.
