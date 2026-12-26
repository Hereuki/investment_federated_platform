// The position of one portfolio in one instrument. The Cypher form of
// portfolio_position.rq.
MATCH (portfolio:Portfolio {id: $portfolio})<-[:HELD_IN]-(holding:Holding)-[:HOLDS_INSTRUMENT]->(instrument:Instrument {id: $instrument})
WHERE portfolio.name IS NOT NULL
  AND instrument.name IS NOT NULL
  AND holding.quantity IS NOT NULL
  AND holding.weightPct IS NOT NULL
RETURN holding.id AS holding, portfolio.id AS portfolio, portfolio.name AS portfolio_name,
       instrument.id AS instrument, instrument.name AS instrument_name,
       holding.quantity AS quantity, holding.weightPct AS weight_pct
ORDER BY holding
