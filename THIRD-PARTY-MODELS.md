# Third-party models

The platform uses two model files that other people made. This page says which, from where,
how large they are and under which licence.

The repository and the images built from it hold **no model file**. The job `model-fetch`
downloads the files at the first start, from the model site `https://huggingface.co`, into
the Docker volume `models`. It takes each file at one fixed commit and checks its size and
SHA-256 (`services/model-fetch/pins.json`). The job prints one log line per model with the
repository, the commit and the licence (`event` `model_pinned`).

## The models

| Model repository | Used by | Commit | Files | Bytes | Size | Licence |
|---|---|---|---|---|---|---|
| `Qwen/Qwen3-4B-GGUF` | `local-llm-<cell>`: the local language model | `bc640142c66e1fdd12af0bd68f40445458f3869b` | 1 | 2 497 280 256 | 2.50 GB (2.33 GiB) | Apache-2.0 |
| `BAAI/bge-small-en-v1.5` | `embedding-<cell>`: turns text into vectors | `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` | 8 | 134 038 167 | 0.134 GB (127.8 MiB) | MIT |

Together: 9 files, 2 631 318 423 bytes (2.63 GB, 2.45 GiB).

The files, with the size and SHA-256 of each, are listed in `services/model-fetch/pins.json`.
Of `Qwen/Qwen3-4B-GGUF` one file is taken: `Qwen3-4B-Q4_K_M.gguf`. Of
`BAAI/bge-small-en-v1.5` eight files are taken: the tokenizer files, the pooling settings
and `onnx/model.onnx`.

A unit test of `services/model-fetch` fails when a row of this table and `pins.json`
disagree (repository, commit, number of files, bytes, licence).

## How each licence was checked

Checked on 2026-12-22, by reading the public pages of the model site at the pinned commits.
Nobody with legal training reviewed this.

### `Qwen/Qwen3-4B-GGUF`: Apache-2.0

| Looked at | Found |
|---|---|
| `README.md` at the pinned commit, the header block | `license: apache-2.0`, and a link to the file `LICENSE` of the repository |
| `LICENSE` at the pinned commit (11 544 bytes) | the text "Apache License, Version 2.0, January 2004"; its copyright line reads "Copyright 2025 Alibaba Cloud" |
| the model site's record of the repository | `license: apache-2.0`; public; no sign-in asked for ("gated": false) |
| the model site's record of `Qwen/Qwen3-4B`, which the model card names as the base model | `license: apache-2.0` (read at its newest commit, not at a pinned one) |

### `BAAI/bge-small-en-v1.5`: MIT

| Looked at | Found |
|---|---|
| `README.md` at the pinned commit, the header block | `license: mit` |
| `README.md` at the pinned commit, section "License" | "FlagEmbedding is licensed under the MIT License. The released models can be used for commercial purposes free of charge." with a link to the file `LICENSE` of the project `FlagOpen/FlagEmbedding` |
| that linked file (its newest state on the code site, 1 065 bytes) | the text "MIT License" |
| the model site's record of the repository | `license: mit`; public; no sign-in asked for ("gated": false) |
| a file `LICENSE` in the model repository at the pinned commit | there is none (the request is answered 404) |

## What is not covered here

- The container images of other people (PostgreSQL, Kafka, Keycloak, the two model servers
  and so on). They are named in `docs/contracts/topology.md`, section 2.
- The Python and JavaScript packages. They are pinned in the `requirements.txt` and
  `package-lock.json` files.

## When a model or a commit changes

1. Change `services/model-fetch/pins.json` with the pin tool (`services/model-fetch/README.md`,
   "Changing a model"). The tool reads the licence the model site states for the repository
   and stops when it is not the one written in `pins.json`.
2. Read the licence at the new commit as above, then change the table and the section of the
   model on this page.
3. Run the test stage of `services/model-fetch`.
