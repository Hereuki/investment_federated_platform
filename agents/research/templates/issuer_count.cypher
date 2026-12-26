// The number of issuers in this view, as one group (a total, aggregate: true). Look-up (kind
// graph), the rewrite of issuer_count.rq (branch 47). An empty view gives no row, as the
// SPARQL GROUP BY does.
MATCH (issuer:Issuer)
RETURN 'view' AS counted_in, count(DISTINCT issuer) AS issuer_count, count(DISTINCT issuer) AS group_size
ORDER BY counted_in
