// One step of the walk down the supply chain of one issuer: its customers, their customers and so
// on (kind traversal, form stepwise; branch 48). Run level by level as issuer_supplier_reach.cypher
// says; `via` is the frontier node that supplies the issuer reached.
MATCH (supplier:Issuer)-[link:SUPPLIES_TO]->(customer:Issuer)
WHERE supplier.id IN $_frontier AND NOT customer.id IN $_visited
RETURN customer.id AS reached, customer.name AS reached_name, supplier.id AS via, supplier.name AS via_name
ORDER BY reached, via
