// The issuer of one instrument. The Cypher form of instrument_issuer.rq.
MATCH (instrument:Instrument {id: $instrument})-[:ISSUED_BY]->(issuer:Issuer)
WHERE instrument.name IS NOT NULL
  AND instrument.instrumentType IS NOT NULL
  AND issuer.name IS NOT NULL
RETURN instrument.id AS instrument, instrument.name AS instrument_name, instrument.instrumentType AS instrument_type,
       issuer.id AS issuer, issuer.name AS issuer_name
ORDER BY issuer
