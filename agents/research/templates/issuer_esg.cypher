// ESG scores of one issuer, newest assessment first. Look-up (kind graph), the rewrite of
// issuer_esg.rq (branch 47). The scores are scaled integers; assessmentDate is a date.
MATCH (assessment:EsgAssessment)-[:ASSESSES]->(issuer:Issuer {id: $issuer})
WHERE issuer.name IS NOT NULL AND assessment.totalScore IS NOT NULL AND assessment.assessmentDate IS NOT NULL
RETURN assessment.id AS assessment, issuer.id AS issuer, issuer.name AS issuer_name,
       assessment.totalScore AS total_score, assessment.environmentScore AS environment_score,
       assessment.socialScore AS social_score, assessment.governanceScore AS governance_score,
       assessment.assessmentDate AS assessment_date
ORDER BY assessment_date DESC, assessment
