// Number of holdings of the mandate portfolio, by weight band. A total: it
// takes no value from the caller and returns one row per band. It names no
// entity: a build of a mandate scope holds exactly one mandate. The Cypher
// form of holding_totals.rq; xregion-query runs it too. The literal 3.0 is in
// percent: the compiler scales it with weightPct (scale 1, so 30).
MATCH (mandate:Mandate)-[:HAS_MANDATE_PORTFOLIO]->(portfolio)<-[:HELD_IN]-(holding:Holding)
WHERE holding.weightPct IS NOT NULL
WITH CASE WHEN holding.weightPct >= 3.0 THEN 'large' ELSE 'other' END AS weight_band, holding
RETURN weight_band, count(holding) AS holding_count, count(holding) AS group_size
ORDER BY weight_band
