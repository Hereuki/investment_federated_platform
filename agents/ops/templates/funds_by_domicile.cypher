// The funds domiciled in one jurisdiction. The Cypher form of
// funds_by_domicile.rq; the sample system's contract sys-sample-dashboard
// calls it too.
MATCH (jurisdiction:Jurisdiction {id: $jurisdiction})<-[:DOMICILED_IN]-(fund:Fund)
WHERE jurisdiction.name IS NOT NULL
  AND fund.name IS NOT NULL
RETURN fund.id AS fund, fund.name AS fund_name, jurisdiction.id AS jurisdiction,
       jurisdiction.name AS jurisdiction_name
ORDER BY fund
