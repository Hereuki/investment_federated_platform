// Number of funds in this view by country of domicile, the largest number
// first. The Cypher form of fund_count_by_domicile.rq: the count is made in a
// WITH, as in the sub-query there, so the RETURN holds no aggregate.
MATCH (fund:Fund)-[:DOMICILED_IN]->(jurisdiction:Jurisdiction)
WITH jurisdiction, count(DISTINCT fund) AS fund_count
WHERE jurisdiction.name IS NOT NULL
RETURN jurisdiction.id AS jurisdiction, jurisdiction.name AS jurisdiction_name, fund_count
ORDER BY fund_count DESC, jurisdiction
