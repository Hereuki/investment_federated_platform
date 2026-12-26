// The client behind one mandate and each contact at that client. The Cypher
// form of mandate_client.rq.
MATCH (mandate:Mandate {id: $mandate})-[:GIVEN_BY]->(client:Client)<-[:CONTACT_FOR]-(contact:ClientContact)
WHERE mandate.name IS NOT NULL
  AND client.name IS NOT NULL
  AND contact.name IS NOT NULL
RETURN mandate.id AS mandate, mandate.name AS mandate_name, client.id AS client, client.name AS client_name,
       contact.id AS contact, contact.name AS contact_name
ORDER BY client, contact
