// a bounded traversal: supply chains of at most three steps
MATCH p = (a:Issuer {id: $issuer})<-[:SUPPLIES_TO*1..3]-(b:Issuer)
RETURN a.id AS issuer, b.id AS supplier, length(p) AS hops
ORDER BY hops, supplier
