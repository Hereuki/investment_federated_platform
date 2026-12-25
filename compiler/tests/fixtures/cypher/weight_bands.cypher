// a total (kind graph, aggregate: true)
MATCH (:Mandate)-[:HAS_MANDATE_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(h:Holding)
WITH CASE WHEN h.weightPct >= 3.0 THEN 'large' ELSE 'other' END AS weight_band, h
RETURN weight_band, count(h) AS holding_count, count(h) AS group_size
ORDER BY weight_band
