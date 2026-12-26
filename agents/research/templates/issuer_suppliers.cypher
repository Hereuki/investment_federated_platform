// Suppliers of one issuer, largest revenue share first. Look-up (kind graph), the rewrite of
// issuer_suppliers.rq (branch 47). A supplier link without a revenue share is not returned.
// revenueSharePct is stored as a scaled integer (scale 1): the order is the same.
MATCH (supplier:Issuer)-[link:SUPPLIES_TO]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND supplier.name IS NOT NULL AND link.revenueSharePct IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, supplier.id AS supplier, supplier.name AS supplier_name,
       link.revenueSharePct AS revenue_share_pct
ORDER BY revenue_share_pct DESC, supplier
