#!/bin/sh
# The compiler's L2 case for translated_sql: build the throw-away project, run the tests, remove
# everything again. Usage, from the repository root:  sh compiler/l2/translate.sh
project="${L2_PROJECT:-ifp-t26tr-l2}"
file=compiler/l2/compose.translate.yaml
docker compose -p "$project" -f "$file" --profile test build || exit 1
docker compose -p "$project" -f "$file" --profile test run --rm test
code=$?
docker compose -p "$project" -f "$file" --profile test down --volumes --remove-orphans
docker image rm "$project/runner" "$project/ontop" "$project/python-base" >/dev/null 2>&1
exit $code
