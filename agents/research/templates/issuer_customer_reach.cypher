// One step of the walk down the supply chain of one issuer: its customers, their customers and so
// on (kind traversal, form stepwise; branch 48). Run level by level as issuer_supplier_reach.cypher
// says.
MATCH (frontier:Issuer)-[:SUPPLIES_TO]->(customer:Issuer)
WHERE frontier.id IN $_frontier AND NOT customer.id IN $_visited
WITH customer, min(frontier.id) AS via_id
MATCH (via:Issuer {id: via_id})-[link:SUPPLIES_TO]->(customer:Issuer)
RETURN customer.id AS reached, customer.name AS reached_name, via.id AS via, via.name AS via_name
ORDER BY reached
