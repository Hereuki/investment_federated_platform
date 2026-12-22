# CMP-13: build the throw-away project, run the tests, remove everything again (Windows PowerShell).
# Usage, from the repository root:  powershell -File compiler/l2/run.ps1
$project = if ($env:L2_PROJECT) { $env:L2_PROJECT } else { "ifp-t08-l2" }
$file = "compiler/l2/compose.test.yaml"
docker compose -p $project -f $file --profile test build
docker compose -p $project -f $file --profile test run --rm test
$code = $LASTEXITCODE
docker compose -p $project -f $file --profile test down --volumes --remove-orphans
exit $code
