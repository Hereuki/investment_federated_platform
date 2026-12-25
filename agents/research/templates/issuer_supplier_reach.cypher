// One step of the walk up the supply chain of one issuer (kind traversal, form stepwise; branch
// 48, generated-layout.md 4.4 "Traversal templates"). The supervisor runs it level by level within
// one POST /v1/run: $_frontier holds the ids reached at the level before (at level 1 the seed, the
// parameter issuer), $_visited every id reached so far; it adds the column _step and stops when a
// level finds nothing (complete) or at the budget or the node cap ("stopped, N steps reached").
// The compiler adds the :Build match, $deny on every node (frontier, supplier, via), the
// provenance of `link` and the limit (node_cap). A supplier reached from several issuers of the
// frontier is reported once, via the smallest id.
MATCH (supplier:Issuer)-[:SUPPLIES_TO]->(frontier:Issuer)
WHERE frontier.id IN $_frontier AND NOT supplier.id IN $_visited
WITH supplier, min(frontier.id) AS via_id
MATCH (supplier:Issuer)-[link:SUPPLIES_TO]->(via:Issuer {id: via_id})
RETURN supplier.id AS reached, supplier.name AS reached_name, via.id AS via, via.name AS via_name
ORDER BY reached
