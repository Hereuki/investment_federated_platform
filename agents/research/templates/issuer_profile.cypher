// Sector node and country of one issuer. Look-up (kind graph), the rewrite of
// issuer_profile.rq (branch 47).
MATCH (issuer:Issuer {id: $issuer})-[link:CLASSIFIED_AS]->(sector:SectorNode)
WHERE issuer.name IS NOT NULL AND sector.name IS NOT NULL AND sector.code IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, issuer.countryCode AS country_code,
       sector.id AS sector, sector.name AS sector_name, sector.code AS sector_code
ORDER BY sector
