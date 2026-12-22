#!/bin/sh
# CMP-13: build the throw-away project, run the tests, remove everything again.
# Usage, from the repository root:  sh compiler/l2/run.sh
project="${L2_PROJECT:-ifp-t08-l2}"
file=compiler/l2/compose.test.yaml
docker compose -p "$project" -f "$file" --profile test build || exit 1
docker compose -p "$project" -f "$file" --profile test run --rm test
code=$?
docker compose -p "$project" -f "$file" --profile test down --volumes --remove-orphans
exit $code
