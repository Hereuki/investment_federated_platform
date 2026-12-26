// The suppliers of the suppliers of one issuer: the second step of its supply chain, a fixed
// number of steps. Look-up (kind graph), the rewrite of issuer_suppliers_of_suppliers.rq
// (branch 47). As today, the middle node (the direct supplier) is not filtered: a look-up gets
// no $deny (drawing 07). The first link needs no revenue share; the second one does.
MATCH (second_supplier:Issuer)-[link:SUPPLIES_TO]->(supplier:Issuer)-[:SUPPLIES_TO]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND supplier.name IS NOT NULL AND second_supplier.name IS NOT NULL
  AND link.revenueSharePct IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, supplier.id AS supplier, supplier.name AS supplier_name,
       second_supplier.id AS second_supplier, second_supplier.name AS second_supplier_name,
       link.revenueSharePct AS revenue_share_pct
ORDER BY supplier, revenue_share_pct DESC, second_supplier
