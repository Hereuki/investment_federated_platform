// Macro indicators one issuer moves with, strongest link first. Look-up (kind graph).
// sensitivityBeta is a scaled integer (scale 2): abs() of it orders the same as abs() of the decimal.
MATCH (issuer:Issuer {id: $issuer})-[link:SENSITIVE_TO]->(indicator:MacroIndicator)
WHERE issuer.name IS NOT NULL AND indicator.name IS NOT NULL AND link.sensitivityBeta IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, indicator.id AS indicator,
       indicator.name AS indicator_name, link.sensitivityBeta AS sensitivity_beta
ORDER BY abs(sensitivity_beta) DESC, indicator
