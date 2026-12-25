// Deal events that target one issuer. Look-up (kind graph), the rewrite of
// issuer_deal_events.rq (branch 47). A build without the restricted list holds no deal event.
MATCH (deal:DealEvent)-[:TARGETS]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND deal.dealStatus IS NOT NULL AND deal.headline IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, deal.id AS deal, deal.dealStatus AS deal_status,
       deal.headline AS headline, deal.indicativeValue AS indicative_value, deal.currency AS currency
ORDER BY deal
