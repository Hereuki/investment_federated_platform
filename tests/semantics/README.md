# The semantics checker

This folder checks the semantic source files of the platform: the ontology
today, and the data products, agents, systems and policies when later branches
add them.

A line marked with * says something that has not been verified yet.

## Run it

You need Docker and nothing else. From the root of the repository:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build fails when a check fails. The last lines of the output name each
failed check.

## What is here

| File | Use |
|---|---|
| `Dockerfile` | The test image. Python 3.13, pinned packages, then pytest. |
| `Dockerfile.dockerignore` | Decides which folders are copied into the image. |
| `requirements.txt` | Every package with its exact version. |
| `pytest.ini` | The pytest settings. A warning is an error. |
| `conftest.py` | Shared fixtures. |
| `semlib.py` | Shared helpers: load the ontology, read shapes, the glossary, the deny list. |
| `dplib.py` | Helpers of the data-product checks: run the generators, read the landing files, the row pipeline of ingestion in plain Python. |
| `agentlib.py` | Helpers of the agent and system checks: read the source files, check a contract, a projection, a template, a question. |
| `sampleworld.py` | A small sample world made from the planted cases, and the running of templates on it. |
| `generatedworld.py` | The views of the agents built from the files the generators write, and the script that prints what each test question returns on them (`agents/TESTPLAN.md`). |
| `denylist.yaml` | What must never appear: names and code forms of licensed schemes in plain text, their category names as hashes only. It was decided to keep this list: it is a guard, not a copy of a scheme (`docs/contracts/CHANGES-AFTER-SEMANTICS.md`, S-06). |
| `schemas/` | The form of each YAML fixture file and of the YAML source files of data products, agents and systems. Also the public JSON Schema of the Open Data Contract Standard 3.2.0, see below. |
| `fixtures/<folder>/` | Test records, one folder per source folder. |
| `test_<folder>_*.py` | The checks, one group of modules per source folder. |

## How to add checks for another folder

You do not change the `Dockerfile`.

1. Name the modules after the source folder: `test_<folder>_<topic>.py`. For
   example `test_dataproducts_contracts.py` for `data-products/` (the folder
   name without the dash).
2. Start each module with `semlib.require_folder("<folder>")`. The module is
   then skipped, with a reason, when the folder does not exist.
3. Put test records in `fixtures/<folder>/`. Give every YAML fixture a schema
   in `schemas/`.
4. The image copies these source folders when they exist: `ontology/`,
   `data-products/`, `agents/`, `systems/`, `policy/`. To copy another folder,
   add one `!<folder>/` line to `Dockerfile.dockerignore`.
5. A new package goes into `requirements.txt` with its exact version, and so
   does every package it pulls in. The image installs with `--no-deps` and
   then runs `pip check`, so a missing or clashing pin fails the build.
6. Reuse `semlib.py`. It can load the ontology, resolve a business word to a
   term (`glossary_index`), list the property rules of a class
   (`shape_paths_by_class`), search a text for licensed scheme names
   (`scan_denylist`) and check dated membership rows (`check_membership`).*
   It also gives the scale of every decimal (`scales`), the ids of the
   concepts of a scheme (`concept_ids`), and the rules a code of a stand-in
   scheme breaks (`refused_code`). Call `refused_code` on the `code` of every
   row that loads a scheme.

## Rules of this folder

- No test reaches the internet. FIBO links are checked for form and against a
  list of addresses that were checked by hand.
- Every file is plain ASCII with LF line ends.
- No file names a real person, a real client or a path on one machine.
- No file holds a category name of a licensed scheme in plain text, not even
  as a test sample. `denylist.yaml` holds hashes of such names; the file says
  how to add one.
- The image needs BuildKit (the default builder of Docker today). The build
  stops if the ignore file was not read.

## A file from outside

`schemas/odcs-json-schema-v3.2.0.json` is the JSON Schema of the Open Data
Contract Standard, version 3.2.0. It comes from the public repository of the
standard (`bitol-io/open-data-contract-standard`) and is under the Apache
License 2.0; the licence text is `schemas/odcs-json-schema-LICENSE.txt`.

| Item | Value |
|---|---|
| File in the repository | `schema/odcs-json-schema-v3.2.0.json` |
| Release tag | `v3.2.0` |
| Commit of the tag | `f0bdad95346905d500be5ef4b2c2d9b1d95223b7` |
| Read on | 2026-12-22 |
| SHA-256 of the file kept here | `f16a70e21518250ace294bc964d4bd3f255cba8157b693d8657079684d9f7c0b` |

One change was made: the file was written again as plain ASCII with an indent
of two spaces (`json.dumps(..., indent=2, ensure_ascii=True)` and a final
newline). The JSON content is the same. The data-product checks validate every
`contract.odcs.yaml` with it, so no network is needed.

The file is pinned to the tag, not to the newest state of the repository. The
two differ in one place today: under `$defs/DataQualityOperators` the tag says
`oneOf`, the newer state says `anyOf`. A check compares the SHA-256, so
another copy does not pass unseen. To renew the file, fetch it at a named tag
or commit, write it again in the same way, and change the table above and the
value `ODCS_SHA256` in `test_dataproducts_contracts.py`.
