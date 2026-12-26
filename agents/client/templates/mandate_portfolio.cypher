// The portfolio of one mandate, with its value and benchmark. The Cypher form
// of mandate_portfolio.rq.
MATCH (mandate:Mandate {id: $mandate})-[:HAS_MANDATE_PORTFOLIO]->(portfolio:Portfolio)-[:BENCHMARKED_AGAINST]->(benchmark:Benchmark)
WHERE mandate.name IS NOT NULL
  AND portfolio.name IS NOT NULL
  AND portfolio.navAmount IS NOT NULL
  AND portfolio.currency IS NOT NULL
  AND benchmark.name IS NOT NULL
RETURN portfolio.id AS portfolio, mandate.id AS mandate, mandate.name AS mandate_name,
       portfolio.name AS portfolio_name, portfolio.navAmount AS nav_amount, portfolio.currency AS currency,
       benchmark.id AS benchmark, benchmark.name AS benchmark_name
ORDER BY portfolio, benchmark
