# compiler

The schema compiler (`docs/contracts/generated-layout.md`, section 8), as far as the demo slice
needs it. It reads `ontology/`, `data-products/`, `agents/risk/`, `systems/*/contract.yaml`,
`policy/caps.yaml` and the rendered `generated/policy/`, and writes the rest of `generated/`.

Only Docker is needed. From the repository root:

```
docker build -f compiler/Dockerfile --target out --output type=local,dest=generated .   # write generated/
docker build -f compiler/Dockerfile --target check .   # fails when the committed generated/ is stale
docker build -f compiler/Dockerfile --target test .    # the check, then the unit tests (tests/)
```

`python -m compiler validate|build|check [--root DIR] [--out DIR] [--committed DIR]` inside the
image. Errors are printed as `<source>:<line>: <code>: <sentence>`, exit code 2.

`generated/policy/` is rendered by `policy/render.Dockerfile`, not here. `release.json` names its
files, so after the policy is rendered again, write `generated/` again with the first command.

## What it writes

| Path under `generated/` | Section | Note |
|---|---|---|
| `db/record/0001..0005_*.sql`, `manifest.json` | 7.2 | ctl, every rec table of the ontology, ts, quarantine, stw views |
| `ontop/risk/mapping.obda`, `ontop/risk/ontology.ttl` | 7.3 | Ontop native mapping; `__BUILD_SCHEMA__` stands for the build schema |
| `templates/risk/<operation>.json`, `templates/_platform/identity_probe.json` | 7.5 | all five Risk operations |
| `contracts/risk.json` | 7.10 | |
| `builder/risk.plan.json` | 7.6 | |
| `ingest/<product>.plan.json`, `checks/<product>.checks.json` | 7.6, 7.7 | every batch product (20); checks also for `market.ticks` |
| `catalog/products.json` | 7.11 | |
| `release.json` | 7.9 | `files` includes `policy/` |

## Not built in the demo branch

- Contracts other than `risk` (research, client, trading, ops, `sys-sample-dashboard`): no
  templates, mappings, plans or compiled contracts for them.
- The steward mapping and lenses (`ontop/steward/`), `openapi/`, `mcp/`, `instructions/`,
  `questions/`, `catalog/glossary.json`, `taxonomies/`, the `--translate` member
  `translated_sql`, the `explain` command.
- The contract gate checks only part of section 8: `unknown_term`, `term_outside_contract`,
  `forbidden_sparql` (by pattern), `parameter_mismatch`, `missing_scale`, `weaker_wall_rule`,
  `missing_public_approval`, `missing_wall_rule`, `row_cap_too_high`, `chain_rule`,
  `stream_source_in_plan`, `unknown_operation`. Not: FIBO links and annotations, `subject_class`,
  `column_type`, `aggregate_rule`, `chunk_rule`, `question_rule`, `breaking_ontology_change`,
  pySHACL.
