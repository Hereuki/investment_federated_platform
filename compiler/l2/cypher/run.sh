#!/bin/sh
# CMP-54, CMP-63 and the EXPLAIN check: build the throw-away project, run the tests, remove everything.
# Usage, from the repository root:  sh compiler/l2/cypher/run.sh
project="${L2_PROJECT:-ifp-t43-l2}"
file=compiler/l2/cypher/compose.cypher.yaml
docker compose -p "$project" -f "$file" --profile test build || exit 1
docker compose -p "$project" -f "$file" --profile test run --rm test
code=$?
docker compose -p "$project" -f "$file" --profile test down --volumes --remove-orphans --rmi local
exit $code
