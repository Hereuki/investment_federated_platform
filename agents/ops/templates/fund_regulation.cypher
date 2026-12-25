// The regulations that govern one fund. The Cypher form of fund_regulation.rq;
// the sample system's contract sys-sample-dashboard calls it too.
MATCH (fund:Fund {id: $fund})-[:GOVERNED_BY]->(regulation:Regulation)
WHERE fund.name IS NOT NULL
  AND regulation.name IS NOT NULL
RETURN fund.id AS fund, fund.name AS fund_name, regulation.id AS regulation, regulation.name AS regulation_name
ORDER BY regulation
