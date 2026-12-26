# Steward mode of the Neo4j supervisor (branch 46)

The supervisor of a steward instance (`neo4j-steward-a|b-<cell>`, `neo4j-steward-allwalls-a|b-<cell>`):
free-form read-only Cypher for stewards on a steward copy of the record, behind guards 1 to 4
(`docs/contracts/api/neo4j-supervisor.md`, sections 2 to 6.4; drawing 07, steward route).

| File | What |
|---|---|
| `clauses.py` | guard 1, the closed clause list: a fail-closed lexer, and the compiler's shared parser `ifp_common.cypher` once branch 43 is in the image (both must pass) |
| `queries.py` | guards 2 to 4 (EXPLAIN type `r`, READ transaction on `neo4j`, timeout, row limit, answer size) and the typed JSON values |
| `instance.py` | the states, the steward load sequence (section 5a), the drain, the load stamp check |
| `neo4j_process.py` | the Neo4j child: configuration, import with one thread, the two starts |
| `app.py` | `POST /v1/cypher`, `GET /v1/status`, `/healthz`, `/readyz` |
| `settings.py` | `NEO4J_MODE`, `STEWARD_COPY_ROLE`, `STEWARD_INSTANCE`, `COPY_DIR`, ... (section 3) |
| `tests/` | L1 (unittest): ONT-05, ONT-47, ONT-49 to ONT-57 at L1, ONT-58 to ONT-82 |
| `l2/` | the test image and the L2 run in the throw-away project `ifp-t46` |

## Integration with the slot image (branch 42)

The contract has one image, `ifp/neo4j-slot`, entry point `python -m supervisor`. This package is
kept apart from branch 42's `supervisor` package so the two could be written in parallel. At
integration two lines join them:

1. `deploy/images/neo4j-slot/Dockerfile`: `COPY services/neo4j-supervisor/steward/ /opt/ifp/steward/`
   and the packages of `steward/requirements.txt` (the Neo4j driver, if branch 42 does not already
   install it).
2. `services/neo4j-supervisor/supervisor/__main__.py`, first thing in `main()`:
   `if os.environ.get("NEO4J_MODE") in ("steward", "steward-allwalls"): from steward.__main__ import main as steward_main; return steward_main()`.

Until then `l2/Dockerfile` builds a test image with the same Neo4j base and settings.

## Guard 1 and the shared parser

`clauses.clauses_from_shared_parser()` names the interface it needs from branch 43:
`ifp_common.cypher.clauses(text) -> list[str]` (every clause, nested ones included, upper case;
subquery expressions as `EXISTS {}`, `COUNT {}`, `COLLECT {}`) and `ifp_common.cypher.CypherSyntaxError`.
If the module is absent the lexer stands alone; if it is present with another interface, every
query is refused (fail closed).
