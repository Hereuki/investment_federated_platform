// generated-layout.md 4.4: a stepwise traversal (one step from the frontier, leaving out the visited set)
MATCH (customer:Issuer)<-[:SUPPLIES_TO]-(supplier:Issuer)
WHERE customer.id IN $_frontier AND NOT supplier.id IN $_visited
RETURN DISTINCT supplier.id AS supplier, supplier.name AS supplier_name, customer.id AS customer
ORDER BY supplier
