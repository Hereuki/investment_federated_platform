// Objective of one mandate and the regulation it is subject to. The Cypher
// form of mandate_profile.rq.
MATCH (mandate:Mandate {id: $mandate})-[:SUBJECT_TO]->(regulation:Regulation)
WHERE mandate.name IS NOT NULL
  AND mandate.objective IS NOT NULL
  AND regulation.name IS NOT NULL
RETURN mandate.id AS mandate, mandate.name AS mandate_name, mandate.objective AS objective,
       regulation.id AS regulation, regulation.name AS regulation_name
ORDER BY regulation
