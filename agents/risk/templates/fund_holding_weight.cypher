// Weight of one instrument in one fund's portfolio. The Cypher form of
// fund_holding_weight.rq.
MATCH (fund:Fund {id: $fund})-[:HAS_PORTFOLIO]->(portfolio)<-[:HELD_IN]-(holding:Holding)-[:HOLDS_INSTRUMENT]->(instrument:Instrument {id: $instrument})
WHERE fund.name IS NOT NULL
  AND holding.weightPct IS NOT NULL
  AND instrument.name IS NOT NULL
RETURN holding.id AS holding, fund.id AS fund, fund.name AS fund_name,
       instrument.id AS instrument, instrument.name AS instrument_name, holding.weightPct AS weight_pct
ORDER BY holding
