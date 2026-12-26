// Investment restrictions of one mandate. The Cypher form of
// mandate_restrictions.rq: the limit and the excluded sector are optional, as
// there; a sector without a name gives no sector, as the OPTIONAL group does.
MATCH (mandate:Mandate {id: $mandate})<-[:RESTRICTS]-(restriction:MandateRestriction)
WHERE mandate.name IS NOT NULL
  AND restriction.restrictionText IS NOT NULL
  AND restriction.restrictionType IS NOT NULL
OPTIONAL MATCH (restriction)-[:EXCLUDES_SECTOR]->(excluded_sector:SectorNode)
WHERE excluded_sector.name IS NOT NULL
RETURN restriction.id AS restriction, mandate.id AS mandate, mandate.name AS mandate_name,
       restriction.restrictionText AS restriction_text, restriction.restrictionType AS restriction_type,
       restriction.limitPct AS limit_pct, excluded_sector.id AS excluded_sector,
       excluded_sector.name AS excluded_sector_name
ORDER BY restriction
