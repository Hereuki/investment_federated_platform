// Domicile, portfolio, registration number and benchmark of one fund. The
// Cypher form of fund_profile.rq: the registration number and the benchmark
// are optional, as there; a benchmark without a name gives no benchmark.
MATCH (jurisdiction:Jurisdiction)<-[:DOMICILED_IN]-(fund:Fund {id: $fund})-[:HAS_PORTFOLIO]->(portfolio:Portfolio)
WHERE fund.name IS NOT NULL
  AND jurisdiction.name IS NOT NULL
  AND portfolio.name IS NOT NULL
OPTIONAL MATCH (portfolio)-[:BENCHMARKED_AGAINST]->(benchmark:Benchmark)
WHERE benchmark.name IS NOT NULL
RETURN fund.id AS fund, fund.name AS fund_name, fund.registrationNumber AS registration_number,
       jurisdiction.id AS jurisdiction, jurisdiction.name AS jurisdiction_name,
       portfolio.id AS portfolio, portfolio.name AS portfolio_name,
       benchmark.id AS benchmark, benchmark.name AS benchmark_name
ORDER BY portfolio, benchmark
