// The holdings of one fund, the largest weight first. The Cypher form of
// fund_holdings.rq.
MATCH (fund:Fund {id: $fund})-[:HAS_PORTFOLIO]->(portfolio)<-[:HELD_IN]-(holding:Holding)-[:HOLDS_INSTRUMENT]->(instrument:Instrument)
WHERE fund.name IS NOT NULL
  AND holding.quantity IS NOT NULL
  AND holding.weightPct IS NOT NULL
  AND instrument.name IS NOT NULL
RETURN holding.id AS holding, fund.id AS fund, fund.name AS fund_name,
       instrument.id AS instrument, instrument.name AS instrument_name,
       holding.quantity AS quantity, holding.weightPct AS weight_pct
ORDER BY weight_pct DESC, instrument
