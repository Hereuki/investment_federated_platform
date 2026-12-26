// Stewardship engagements with issuers, by status. The Cypher form of
// stewardship_engagements.rq: the status column is the parameter, as the
// .rq binds it; the date is optional.
MATCH (issuer:Issuer)<-[:ENGAGES_WITH]-(engagement:Engagement)-[:CONCERNS_TOPIC]->(topic:EsgTopic)
WHERE engagement.engagementStatus = $status
  AND engagement.summary IS NOT NULL
  AND issuer.name IS NOT NULL
  AND topic.name IS NOT NULL
RETURN engagement.id AS engagement, issuer.id AS issuer, issuer.name AS issuer_name,
       topic.id AS topic, topic.name AS topic_name, $status AS engagement_status,
       engagement.summary AS summary, engagement.engagementDate AS engagement_date
ORDER BY engagement
