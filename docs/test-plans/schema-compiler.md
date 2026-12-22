# Test plan - schema compiler

| | |
|---|---|
| Element | The schema compiler: one program that derives every generated file from the ontology, the data-product contracts and the agents' contracts |
| Folder | `compiler/` (program and tests); its output is `generated/`, committed |
| Design | sections 3.1, 3.2, 3.3 (build identity), 5.2, 8; fix H1, D1, C6; drawing 04 "the compiler as the single source of generated files" |
| Enforcement | the **contract compatibility gate**: a change that breaks a contract fails here, before anything runs |

## What it must do

1. Read the ontology (classes, relations, SHACL shapes, FIBO links), the stand-in taxonomies, the data-product
   contracts and each agent's and system's contract, projection spec and templates.
2. Write, into `generated/`:
   - numbered, additive migrations for the record tables (one table per class and per relation, with the seven
     tag columns and their constraints);
   - Ontop mappings per contract, and lenses for the steward views;
   - per-contract OpenAPI 3.1 documents and MCP tool lists, with identical operations;
   - the query templates, each with the **build-identity check inserted by the compiler**;
   - data checks for ingestion, compiled from the SHACL shapes;
   - policy data (wall names, contract -> template lists).
3. Be deterministic: the same inputs give byte-identical outputs.
4. Run as a test ("regenerating changes nothing") and as a developer tool in a container. It does not run when
   the stack starts.

## What it must refuse (the compile fails, with the file and the reason)

- A class with no FIBO link and no explicit "no equivalent" marker (decision D5).
- A contract or template that uses a term the ontology does not have.
- A template with a blank that has no declared type, or a hand-written identity check that differs from the
  compiler's.
- A projection spec or mapping that contains SQL or code.
- A data-product contract with no wall rule or no residency.
- A change that would need a non-additive migration (dropping or renaming a table or column).
- An OpenAPI operation list that differs from the MCP tool list for the same contract.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| CMP-01 | L1 | Compile the repository's real inputs and compare with the committed `generated/` | No difference | fix H1 |
| CMP-02 | L1 | Compile twice; compile in a different folder order | Byte-identical output | determinism |
| CMP-03 | L1 | A fixture class with no FIBO link and no marker | Compile fails naming the class | decision D5 |
| CMP-04 | L1 | A fixture contract using a term that is not in the ontology | Compile fails naming contract and term | compatibility gate |
| CMP-05 | L1 | Remove a property that one agent's template uses | Compile fails naming every contract and template affected | compatibility gate |
| CMP-06 | L1 | Every generated template | Contains the identity check in the compiler's exact form | fix D1 |
| CMP-07 | L1 | A template written by a team that already contains its own identity join, or none | The compiler inserts its own; a conflicting hand-written one fails the compile | fix D1 |
| CMP-08 | L1 | A template with an untyped blank | Compile fails | design 3.2 typed encoders |
| CMP-09 | L1 | A projection spec with an SQL fragment | Compile fails | review 2 minor 8 |
| CMP-10 | L1 | For every contract: compare the OpenAPI operation list with the MCP tool list | Identical names, parameters and result schemas | design 5.2 |
| CMP-11 | L1 | Validate every generated OpenAPI document against the OpenAPI 3.1 schema | Valid | design 5.2 |
| CMP-12 | L1 | Generated record migrations: every table | Has the seven tag columns; `walls` is `text[]` NOT NULL with the registered-wall check; `residency` NOT NULL with its check; the append-only trigger | EP1, fix D2 |
| CMP-13 | L2 | Apply the generated migrations to an empty record database; apply them again | Tables exist; the second run changes nothing | fix C6 |
| CMP-14 | L1 | Add a class to a fixture ontology and recompile | One new numbered migration is added; earlier migrations are unchanged | fix C6 |
| CMP-15 | L1 | Rename a class in a fixture ontology | Compile fails: "non-additive change" with what to do | fix C6 |
| CMP-16 | L2 | Load a generated mapping into the real Ontop image against a fixture build schema | Ontop starts and answers the contract's templates; no lens is needed for build tables | decision D3 |
| CMP-17 | L2 | Steward lenses over views of the record tables | Ontop starts with them; keys declared in the lens hold in the data (each is a data check) | drawing 04 |
| CMP-18 | L1 | Compile the SHACL shapes into data checks; run them on a fixture row set with one bad row | The bad row is reported, the good ones pass | drawing 01 map + validate |
| CMP-19 | L1 | A data-product contract with no wall rule | Compile fails | EP1 |
| CMP-20 | L1 | Fingerprint of `generated/` | Stable for the same inputs; this is the value services report in `release.loaded` | fix E2 |
| CMP-21 | L1 | The compiler's own image | Has a `test` target; needs nothing on the host | fix H7 |
| CMP-22 | L1 | A system's contract (`systems/<system>/`) | Compiles to its own OpenAPI document with "no wall" operations only | fix G1 |

## Test data

- The repository's real inputs; a small fixture ontology with two classes and one relation; fixture contracts
  for each failure.

## How to run

```
docker build --target test -f compiler/Dockerfile .
```

The build context is the repository root, because the compiler reads `ontology/`, `data-products/`, `agents/`,
`systems/` and `policy/`, and compares with `generated/`.
