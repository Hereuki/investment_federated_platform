// Factor exposures of one portfolio, largest size first. The Cypher form of
// portfolio_factor_exposures.rq.
MATCH (portfolio:Portfolio {id: $portfolio})<-[:EXPOSURE_OF]-(exposure:FactorExposure)-[:TO_FACTOR]->(factor:RiskFactor)
WHERE portfolio.name IS NOT NULL
  AND exposure.exposureValue IS NOT NULL
  AND factor.name IS NOT NULL
RETURN exposure.id AS exposure, portfolio.id AS portfolio, portfolio.name AS portfolio_name,
       factor.id AS factor, factor.name AS factor_name, exposure.exposureValue AS exposure_value
ORDER BY abs(exposure_value) DESC, factor
