// generated-layout.md 4.4: a look-up
MATCH (:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)
      -[:HOLDS_INSTRUMENT]->(instrument:Instrument)
RETURN holding.id AS holding, $fund AS fund, instrument.id AS instrument,
       instrument.name AS instrument_name, holding.weightPct AS weight_pct
ORDER BY holding
