# Drawings

Each drawing is an Excalidraw file with a PNG export of the same name. A drawing is the record
of a design step: it is accepted before the plan and the code that follow it
(`docs/design/design.md`, section 10).

| Drawing | What it shows | Status |
|---|---|---|
| `01-logical-architecture` | the logical parts of the platform | in force |
| `02-runtime-flows` | how a question travels | in force |
| `03-governance-and-trust-boundaries` | walls, regions and the trust boundaries | in force |
| `04-technology-options` | the options weighed for serving the graph | replaced by 07 where it shows serving |
| `05-option-b-virtual-graph` | the virtual graph chosen first | replaced by 07 where it shows serving |
| `06-compose-microservices` | the Compose services and networks | replaced by 07 where it shows serving; the rest in force |
| `07-neo4j-serving-proposal` | serving on Neo4j Community and GDS, one instance per live build behind the slot supervisor, and the steward instances (revision 7, accepted 2026-12-25) | in force; applied in branches 42 to 54 |
| `08-query-plans-proposal` | query plans: when no approved query fits, the local model writes a plan in the words of its agent's projection; the platform checks it, compiles it inside the slot supervisor and labels the answer; ask-service ranks candidate operations by embedding (revision 2, 2026-12-27) | asked by the owner on 2026-12-27 ("draw the option C proposal and implement it"); built in branch 56b |

Since branch 54 every build and the steward route are served as drawing 07 shows. Drawings 04 to
06 are kept unchanged as the record of the earlier design; `docs/contracts/topology.md` describes
the running topology.
