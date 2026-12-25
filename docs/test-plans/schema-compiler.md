# Test plan - schema compiler

| | |
|---|---|
| Element | The schema compiler: one program that derives every generated file from the ontology, the data-product contracts and the agents' contracts |
| Folder | `compiler/` (program and tests); its output is `generated/`, committed |
| Design | sections 3.1, 3.2, 3.3 (build identity), 5.2, 8; fix H1, D1, C6; drawing 04 "the compiler as the single source of generated files"; drawing 07 (Neo4j replaces the virtual graph: the Cypher checker, the label map, the export plan; decisions 4a) |
| Enforcement | the **contract compatibility gate**: a change that breaks a contract fails here, before anything runs. From branch 43 also part of the restriction wall: the deny filter on traversals and algorithms rests on the checker (drawing 07, risks) |

## What it must do

1. Read the ontology (classes, relations, SHACL shapes, FIBO links), the stand-in taxonomies, the data-product
   contracts and each agent's and system's contract, projection spec and templates.
2. Write, into `generated/`:
   - numbered, additive migrations for the record tables (one table per class and per relation, with the seven
     tag columns and their constraints);
   - Ontop mappings per contract, and lenses for the steward views (until branch 54);
   - from branch 43: the Cypher form of each template, checked against the closed allow-list of
     `generated-layout.md` 4.4, with the `:Build` match, the provenance columns, `limit + 1` and,
     for traversals and algorithms, the `$deny` filter inserted by the compiler; the algorithm
     texts (count, projection, estimate, stream, mapping back); the label map, the deny expansion
     per contract, the export plan per projection and the steward export
     (`generated-layout.md`, 7.3, 7.5, 7.6, 7.13);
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
- From branch 43, in a Cypher template: anything outside the closed allow-list (a clause,
  expression form, function or procedure not named in `generated-layout.md` 4.4); a function or
  parameter only the compiler writes; an unbounded or misplaced variable-length pattern; `LIMIT`;
  a label or property outside the contract or the label map; a decimal expression other than
  compare, `+`, `-` and `sum` at one scale; in a traversal or algorithm, a form the deny filter
  cannot reach.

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
| CMP-16 | L2 | Load a generated mapping into the real Ontop image against a fixture build schema (until branch 54; goes in 54) | Ontop starts and answers the contract's templates; no lens is needed for build tables | decision D3 |
| CMP-17 | L2 | Steward lenses over views of the record tables (Ontop, until branch 54; goes in 54) | Ontop starts with them; keys declared in the lens hold in the data (each is a data check) | drawing 04 |
| CMP-18 | L1 | Compile the SHACL shapes into data checks; run them on a fixture row set with one bad row | The bad row is reported, the good ones pass | drawing 01 map + validate |
| CMP-19 | L1 | A data-product contract with no wall rule | Compile fails | EP1 |
| CMP-20 | L1 | Fingerprint of `generated/` | Stable for the same inputs; this is the value services report in `release.loaded` | fix E2 |
| CMP-21 | L1 | The compiler's own image | Has a `test` target; needs nothing on the host | fix H7 |
| CMP-22 | L1 | A system's contract (`systems/<system>/`) | Compiles to its own OpenAPI document with "no wall" operations only | fix G1 |

### The Cypher form, the checker and the Neo4j files (drawing 07)

Written in branch 41, passing in the branch named. The conformance suite is the set of cases
marked **hostile**: one case per hole the reviews found (review 07, revision 5, B1 items 1 to 6,
and the list of branch 43). A reviewer who did not write the checker reads it with this suite
(merge gate of branch 43). Fixture contracts and templates live in `compiler/tests/fixtures/`.

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| CMP-23 | L1 | Parse every fixture `.cypher` file with `ifp_common.cypher` | A syntax tree per file; a text that does not parse fails with `cypher_syntax` naming file and line | drawing 07 checker | 43 |
| CMP-24 | L1 | Walk the allow-list of `generated-layout.md` 4.4 table by table: one fixture per allowed clause, expression form and function, one per refused one | Every allowed form compiles; every refused form fails with the code the table names; a construct named in no table (a fixture with `vector.similarity.cosine`, `apoc.coll.sum`, `SHORTEST 1`) fails: the list is closed | drawing 07, review r6 condition (a) | 43 |
| CMP-25 | L1 | **hostile**: `RETURN gds.util.asNode(0).id` and `RETURN [n IN gds.util.asNodes(range(0, 60000)) \| n.id]` in team text | `compiler_only_function` (and `function_not_allowed` for `range`) | review r5 B1.1 | 43 |
| CMP-26 | L1 | **hostile**: `CALL gds.graph.project('g', 'Issuer', 'SUPPLIES_TO')` (the native projection) | `procedure_not_allowed` | review r5 B1.2 | 43 |
| CMP-27 | L1 | **hostile**: `CALL gds.graph.project.cypher('g', 'MATCH (n) RETURN id(n) AS id', '...')` | `procedure_not_allowed` | review r5 B1.2 | 43 |
| CMP-28 | L1 | **hostile**: `CALL gds.louvain.stream('other')`, `CALL gds.graph.list()`, a graph-name argument in any form | `procedure_not_allowed` | review r5 B1.3 | 43 |
| CMP-29 | L1 | **hostile**, kind `traversal`: a pattern comprehension `[(s)<-[:SUPPLIES_TO]-(x) \| x.id]`, a `COUNT {}`, an `EXISTS {}` and a `COLLECT {}` over supply links | each compiled text holds `NOT x.id IN $deny` for every node inside the expression; a bare pattern predicate `WHERE (a)-[:SUPPLIES_TO]->(b)` fails with `deny_unfilterable` | review r5 B1.4 | 43 |
| CMP-30 | L1 | **hostile**, kind `traversal`: `p = (a)-[:SUPPLIES_TO*1..3]->(b)`, a quantified path `((x)-[:SUPPLIES_TO]->(y)){1,3}`, `shortestPath((a)-[:SUPPLIES_TO*1..4]-(b))`, each without a path variable | the compiler names the path and adds `all(_x IN nodes(p) WHERE NOT _x.id IN $deny)` | review r5 B1.5 | 43 |
| CMP-31 | L1 | **hostile**: `startNode(r)`, `endNode(r)`, `properties(r)`, `properties(n)`, `keys(n)`, `n {.*}` | `function_not_allowed` (the first five), `clause_not_allowed` (the map projection) | review r5 B1.6 | 43 |
| CMP-32 | L1 | **hostile**: `UNION`, `UNION ALL`, `CALL { MATCH ... RETURN ... }`, `CALL { } IN TRANSACTIONS`, `USE system`, `USE neo4j` | `clause_not_allowed` each | review r5 B1, plan branch 43 | 43 |
| CMP-33 | L1 | **hostile**: every write clause by name (`CREATE`, `MERGE`, `SET`, `DELETE`, `DETACH DELETE`, `REMOVE`, `FOREACH`), `LOAD CSV FROM 'file:///etc/passwd'`, `FINISH` | `clause_not_allowed` each | plan branch 43 | 43 |
| CMP-34 | L1 | **hostile**: administration and instance commands: `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS 'x'`, `SHOW SETTINGS`, `CREATE USER u SET PASSWORD 'p'`, `ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'`, `CREATE INDEX ...`, `DROP DATABASE neo4j`; the prefixes `EXPLAIN`, `PROFILE`, `CYPHER runtime=slotted` | `clause_not_allowed` each | review r5 B2, plan branch 43 | 43 |
| CMP-35 | L1 | **hostile**: `CALL dbms.listConfig()`, `CALL db.labels()`, `CALL tx.setMetaData({})`, `RETURN dbms.queryJmx('x')` | `procedure_not_allowed` / `function_not_allowed` (the slot's allow-list cannot exclude these, branch 40 NSF-02) | branch 40 fact 2 | 43 |
| CMP-36 | L1 | **hostile**: an unbounded variable-length pattern `-[:SUPPLIES_TO*]->`, `*1..`, `*1..5` (above `chain_depth_cap` 4) in a traversal | `unbounded_pattern` each | drawing 07 checker | 43 |
| CMP-37 | L1 | **hostile**: `-[:SUPPLIES_TO*1..2]->` and `$_frontier` in a look-up (kind `graph`) | `pattern_kind` | drawing 07 checker | 43 |
| CMP-38 | L1 | **hostile**: `LIMIT 101` in team text; `SKIP $n` with an integer parameter | `limit_in_template`; the `SKIP` compiles | review r5 M1 | 43 |
| CMP-39 | L1 | **hostile**: `gds.similarity.jaccard(a, b)`, `gds.similarity.cosine(a._fastrp, b._fastrp)`, `$deny`, `$_graph`, `$_build_id` in team text | `compiler_only_function` (and `label_not_in_contract` for `_fastrp`) | review r6 condition (b) | 43 |
| CMP-40 | L1 | **hostile**: an aggregate template with an entity parameter; with an `entity` column; with a `string` column; without `group_size` | `aggregate_rule` each | review r5 M1, `generated-layout.md` 4.4 | 43 |
| CMP-41 | L1 | **hostile**: `avg(h.weightPct)`, `h.weightPct / 2`, `h.weightPct * h.quantity`, `h.weightPct + e.exposureValue` (scales 1 and 2), `toString(h.weightPct)`, `toFloat(...)` | `function_not_allowed` or `decimal_expression` each | review r5 M2 | 43 |
| CMP-42 | L1 | **hostile**: `id(n)`, `elementId(n)`, `rand()`, `date()`, `datetime.realtime()`, `n.name =~ '.*'` | `function_not_allowed`; the regex `clause_not_allowed` | `generated-layout.md` 4.4 | 43 |
| CMP-43 | L1 | **hostile**: `MATCH (b:Build) RETURN b.buildId`; `RETURN h.walls`, `h.residency`, `h._fastrp`; a label of another contract (`:Client` in the Risk contract); a label expression `(n:Issuer\|Instrument)`, `(n:%)` | `label_not_in_contract` each; `MATCH (n)` alone `clause_not_allowed` | drawing 07, 4.2 terms | 43 |
| CMP-44 | L1 | Every rule of today's 4.4 on the Cypher form: an untyped subject; an entity parameter not returned in every row; a column type that does not fit; a decimal column without scale; no `ORDER BY`; an `ORDER BY` whose last key is not unique; an aggregate in the final `RETURN` of a template with `aggregate: false` | `subject_class`, `parameter_mismatch`, `column_type`, `missing_scale`, the `ORDER BY` rule, the aggregate rule, each under its old name | review r5 M1 | 43 |
| CMP-45 | L1 | Generator, every compiled Cypher text of the release (`cypher`, `traversal.step`, every text of `algorithm`) | Each begins with the `:Build` match in the compiler's exact form; a template file that writes its own `:Build` match fails | drawing 07, fix D1 | 43 |
| CMP-46 | L1 | Generator: provenance columns and limit | `_prov_source`, `_prov_valid_from`, `_prov_valid_to`, `_prov_known_at` from the `provenance_of` node or relationship; none in a total; `LIMIT <limit + 1>` after the final `ORDER BY`; `node_cap` for a traversal; `_prov_walls` in traversals and algorithms | review r5 M1 | 43 |
| CMP-47 | L1 | Generator: `$deny` only where it belongs | Every `deny: true` template holds `NOT ... IN $deny` on every node the syntax tree has (named, unnamed, inner path, comprehension, subquery expression), checked by walking the compiled text's own tree; no template of kind `graph` (totals included, `issuer_suppliers_of_suppliers` included) holds `$deny` | drawing 07, review r6 R2 | 43 |
| CMP-48 | L1 | Algorithm templates: one fixture per algorithm (`louvain`, `leiden`, `wcc`, `bfs`, `dijkstra`, `yens`, `jaccard`, `cosine`); `yens` with `k: 4`, `jaccard` with `k: 11`; a subgraph type not in the contract; `dijkstra` on a subgraph without weight | each but `jaccard` and `cosine` compiles to count, projection, estimate, stream with mapping back, `concurrency: 1`, the seed and `maxIterations`/`maxLevels` as written, `$deny` again after `gds.util.asNode`, the community named by its smallest member id; `jaccard` and `cosine` compile to the stream-only form (count and stream; `project` and `estimate` null; CMP-66); the four faults fail with `algorithm_rule` | drawing 07, "Operations by kind" | 43 |
| CMP-49 | L1 | The size rule: a subgraph type with `size_rule` above `caps.projection_max_nodes`; one without `size_rule`; an algorithm template with `node_cap` above the cap | `algorithm_rule`; the compiled `size_rule` equals the caps; `algorithm_rule` | left-out 24 (b) | 43 |
| CMP-50 | L1 | Traversal templates: a stepwise step without `$_frontier`; without `frontier_column`; a bounded traversal; a traversal with `limit` | `traversal_rule` (three times); the bounded one compiles with `form: bounded` | drawing 07, review r5 m6 | 43 |
| CMP-51 | L1 | Decimals: a decimal parameter compared with `weightPct`; one compared with nothing; the literal `3.0` compared with `weightPct` | `cypher_parameters` gives scale 1; `decimal_expression`; the compiled text holds `30` | review r5 M2 | 43 |
| CMP-52 | L1 | The label map: every class, relation, attribute and property of the ontology | one label per class (local name), one type per relation (upper snake case), every decimal with its scale, the tag properties, the `:Build` node, `_fastrp`, and `not_imported` listing `d_*`, `score`, `reach_*`, `chunk`, `tick_slice` and the bookkeeping tables; `ifp:Link` is no label | drawing 07 mapping table | 43 |
| CMP-53 | L1 | The deny expansion: the Risk fixture with `defining_relations` (holding by instrument, instrument by issuer); a contract without them; an entry naming a relation outside the contract | the SQL steps in order with `rounds` 2; `steps: []`; `deny_expansion_rule` | review r4 finding 15, r5 m5 | 43 |
| CMP-54 | L2 | Run the deny expansion of CMP-53 on a fixture build schema as its reader, with the restricted issuer `ISS-GL-0042` | the expanded set holds the issuer, its instrument and every holding in that instrument, and nothing else | review r4 finding 15 | 43 |
| CMP-55 | L1 | The export plan of every projection | lists only `n_`, `e_` and `build_identity`; `d_`, `score`, `reach_`, `chunk`, `tick_slice`, `source_stamp`, `manifest`, `withheld_count` are in `not_exported`; every file has `order_by` its primary key; `threads: 1`; decimal columns typed `:long` with their scale; the FastRP settings (256, seed 42, concurrency 1) | drawing 07, review r5 M3, left-out 24 (a) | 43 |
| CMP-56 | L1 | The steward export | every `stw` view of a class or relation; `stw.rejected_record` only under `allwalls_only`; the load stamp; no `_fastrp`, no `:Build` | drawing 07 steward route, review r5 M5 | 46 |
| CMP-57 | L1 | The platform's Neo4j templates (`_platform/build_node`, `publish_counts`, `publish_walls`, `publish_residency`, `write_probe`) | each holds the `:Build` match; only `write_probe` holds a write clause; they are compiled outside the team checker and no team template id starts with `_platform/` | drawing 07 publish tests | 44 |
| CMP-58 | L1 | Two engines: a template with a `.rq` only; with `.rq` and `.cypher`; an algorithm template; the compiled contract | `engines` `["ontop"]`, `["neo4j", "ontop"]` (ontop until branch 54), `["neo4j"]`; the compiled contract's operations carry `kind` and `engines` | plan phase H rule 5 | 43 |
| CMP-59 | L1 | Regenerate the release of branch 43 (no team template rewritten there) | `generated/` is unchanged apart from the new members and files; every `sparql` member and every file under `generated/ontop/` is byte-identical to before (until branch 54) | plan branch 43 | 43 |
| CMP-60 | L1 | The caps added for drawing 07 | `generated/policy/data.json` `caps` holds the eleven new keys with the values of `generated-layout.md` 5 | decisions 4a caps | 45 |
| CMP-61 | L2 | Load the slice fixture build with the export plan into the real `ifp/neo4j-slot` image and run the compiled Cypher of `risk/factor_exposure_changes` | rows equal the SQL-computed expected answer; decimals come back as scaled integers | drawing 07 | 43 (expected to fail until 42: the image's supervisor) |
| CMP-62 | L1 | **hostile**, the list is closed: team templates using constructs that no table of 4.4 names: `toStringOrNull(x)`, `char_length(x)`, `db.nameFromElementId(x)`, `vector.similarity.cosine(a, b)`, `INSERT (n:Fund)`, `CALL () { MATCH (n) RETURN n }`; and the named refusals not tested elsewhere: `labels(n)`, `reduce(...)`, `=~`, `n[$k]` | each refused with its code (`function_not_allowed`, `clause_not_allowed`, `compiler_only_function`); nothing generated | review of branch 41 (allow-list sign-off), review r5 B1 | 43 |
| CMP-63 | L2 | An `OPTIONAL MATCH` traversal step whose neighbour is in `$deny` | the denied neighbour comes back null, never its id | review r5 B1 | 43 |
| CMP-64 | L1 | The compiler-only table against the slot's settings: parse `dbms.security.procedures.allowlist` and `.unrestricted` of `deploy/images/neo4j-slot/neo4j.conf`; collect every `gds.*` name in the compiled `algorithm` texts and the load step | the allow-list equals the compiler-only table of 4.4 by name; every `gds.*` name the compiler writes is in it | review of branch 41 (allow-list sign-off) | 43 |
| CMP-68 | L1 | The generated `Envelope` schema against `api/query-api.md` 5.1 and `tokens.md` 4.3/4.4: the example of 4.5 in its branch-45 form (Ontop engine), the same on Neo4j, the traversal of 4.5; an envelope without `completion`/`engine`, a Neo4j engine without its seed, an Ontop engine with a GDS version, an unknown mark, an unknown completion state | the three pass (also with the query API's own checker); the five fail | integration of phase H (tests/contract QRY-27: `completion`, `engine` and `provenance.walls` "not allowed" on a valid answer) | integration of phase H |
| CMP-67 | L1 | The platform's Neo4j templates (generated-layout.md 7.5) | `generated/templates/_platform/` holds `build_node`, `publish_counts`, `publish_walls`, `publish_residency` and `write_probe`: kind `graph`, engines `neo4j`, `deny` false, the `:Build` match in every part, a write clause only in `write_probe`, parameters `walls` and `region` only where named; the columns of 7.5 | integration of phase H (only `identity_probe.json` was generated; every Neo4j publish test answered `template_not_found`) | integration of phase H |
| CMP-66 | L1 | The two similarity forms, `jaccard` and `cosine` | stream-only: a count with the `:Build` match and `$deny` on every node whose `nodes` are every candidate of the stream (the given node included; for `cosine` those with `_fastrp`) and whose `relationships` are the subgraph's relationships touching one, each once; the stream keeps `LIMIT node_cap`, which never cuts because the count refuses above it; `project` and `estimate` null; no text names `$_graph` | owner's decision of 2026-12-25 (count, then stream) | integration of phase H |
| CMP-65 | L1, L2 | `jaccard` on a subgraph with a peer pair stored in both directions and a mutual supply pair (found at integration: 0.200 and 0.250 instead of 0.333, research-q21) | the compiled neighbour lists keep each neighbour once (`COLLECT { ... RETURN DISTINCT id(x) }`); on Neo4j the score is exactly 333 at scale 3 | integration of phase H | 43 |

`compiler/tests/test_translate.py` (the reserved fall-back to translated SQL, Ontop, until branch 54)
and the cases CMP-16 and CMP-17 go in branch 54 with Ontop; the plan of branch 54 lists them as removed.

## Test data

- The repository's real inputs; a small fixture ontology with two classes and one relation; fixture contracts
  for each failure.
- From branch 43: one fixture `.cypher` file per row of the allow-list tables and per hostile case; one
  algorithm `.yaml` per algorithm; the Risk fixture contract with `subgraphs` and `defining_relations`; a
  fixture build schema for CMP-54 and CMP-61.

## How to run

```
docker build --target test -f compiler/Dockerfile .
```

The build context is the repository root, because the compiler reads `ontology/`, `data-products/`, `agents/`,
`systems/` and `policy/`, and compares with `generated/`.
