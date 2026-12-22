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
| `denylist.yaml` | Names and code forms of licensed schemes that must never appear. |
| `schemas/` | The form of each YAML fixture file. |
| `fixtures/<folder>/` | Test records, one folder per source folder. |
| `test_<folder>_*.py` | The checks, one group of modules per source folder. |

## How to add checks for another folder

You do not change the `Dockerfile`.

1. Name the modules after the source folder: `test_<folder>_<topic>.py`. For
   example `test_data_products_contracts.py` for `data-products/`.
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
   (`shape_paths_by_class`) and search a text for licensed scheme names
   (`scan_denylist`).*

## Rules of this folder

- No test reaches the internet. FIBO links are checked for form and against a
  list of addresses that were checked by hand.
- Every file is plain ASCII with LF line ends.
- No file names a real person, a real client or a path on one machine.
