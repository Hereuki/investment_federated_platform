// The slice template. Factor exposures of one portfolio with their change
// over the last week, largest change first. The Cypher form of
// factor_exposure_changes.rq: a property the .rq reads must be there.
MATCH (portfolio:Portfolio {id: $portfolio})<-[:EXPOSURE_OF]-(exposure:FactorExposure)-[:TO_FACTOR]->(factor:RiskFactor)
WHERE portfolio.name IS NOT NULL
  AND exposure.exposureValue IS NOT NULL
  AND exposure.previousExposureValue IS NOT NULL
  AND exposure.weeklyChange IS NOT NULL
  AND factor.name IS NOT NULL
RETURN exposure.id AS exposure, portfolio.id AS portfolio, portfolio.name AS portfolio_name,
       factor.id AS factor, factor.name AS factor_name, exposure.exposureValue AS exposure_value,
       exposure.previousExposureValue AS previous_value, exposure.weeklyChange AS weekly_change
ORDER BY abs(weekly_change) DESC, factor
