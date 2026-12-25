// Instruments one issuer has issued. Look-up (kind graph), the rewrite of
// issuer_instruments.rq (branch 47).
MATCH (instrument:Instrument)-[:ISSUED_BY]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND instrument.name IS NOT NULL AND instrument.instrumentType IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, instrument.id AS instrument,
       instrument.name AS instrument_name, instrument.instrumentType AS instrument_type,
       instrument.currency AS currency
ORDER BY instrument
