// One step of the walk up the supply chain of one issuer (kind traversal, form stepwise; branch
// 48, generated-layout.md 4.4 "Traversal templates"). The supervisor runs it level by level within
// one POST /v1/run: $_frontier holds the ids reached at the level before (at level 1 the seed, the
// parameter issuer), $_visited every id reached so far; it adds the column _step and stops when a
// level finds nothing (complete) or at the budget or the node cap ("stopped, N steps reached").
// The compiler adds the :Build match, $deny on both nodes, the provenance of `link` and the limit
// (node_cap). One row per supply link that reaches a new issuer: an issuer reached from two
// issuers of the frontier has two rows. `via` is a frontier node: at level 1 the seed itself.
MATCH (supplier:Issuer)-[link:SUPPLIES_TO]->(customer:Issuer)
WHERE customer.id IN $_frontier AND NOT supplier.id IN $_visited
RETURN supplier.id AS reached, supplier.name AS reached_name, customer.id AS via, customer.name AS via_name
ORDER BY reached, via
