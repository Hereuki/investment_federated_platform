// Value, currency and benchmark of one portfolio. The Cypher form of
// portfolio_overview.rq.
MATCH (portfolio:Portfolio {id: $portfolio})-[:BENCHMARKED_AGAINST]->(benchmark:Benchmark)
WHERE portfolio.name IS NOT NULL
  AND portfolio.navAmount IS NOT NULL
  AND portfolio.currency IS NOT NULL
  AND benchmark.name IS NOT NULL
RETURN portfolio.id AS portfolio, portfolio.name AS portfolio_name, portfolio.navAmount AS nav_amount,
       portfolio.currency AS currency, benchmark.id AS benchmark, benchmark.name AS benchmark_name
ORDER BY benchmark
