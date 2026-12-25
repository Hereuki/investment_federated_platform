// Board members and officers of one issuer. Look-up (kind graph), the rewrite of
// issuer_officers.rq (branch 47).
MATCH (officer:Person)-[link:HOLDS_ROLE_AT]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND officer.name IS NOT NULL AND link.roleTitle IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, officer.id AS officer, officer.name AS officer_name,
       link.roleTitle AS role_title, link.governanceBody AS governance_body
ORDER BY officer
