// The number of issuers in this view classified in each sector node, the largest number first.
// Look-up (kind graph), the rewrite of issuer_count_by_sector.rq (branch 47): the count is
// made in a WITH (the sub-query of the .rq); the RETURN has no aggregate (aggregate: false).
MATCH (issuer:Issuer)-[:CLASSIFIED_AS]->(sector:SectorNode)
WITH sector, count(DISTINCT issuer) AS issuer_count
WHERE sector.name IS NOT NULL AND sector.code IS NOT NULL
RETURN sector.id AS sector, sector.name AS sector_name, sector.code AS sector_code, issuer_count
ORDER BY issuer_count DESC, sector
