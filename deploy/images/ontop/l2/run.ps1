# L2 of ifp/ontop on Windows PowerShell: the same steps as run.sh. From the repository root:
#   powershell -File deploy/images/ontop/l2/run.ps1
$project = if ($env:L2_PROJECT) { $env:L2_PROJECT } else { "ifp-t14" }
$file = "deploy/images/ontop/compose.test.yaml"
docker compose -p $project -f $file --profile test build
if ($LASTEXITCODE -ne 0) { exit 1 }
docker compose -p $project -f $file --profile test run --rm test
$code = $LASTEXITCODE
$slot = docker compose -p $project -f $file --profile test ps -q ontop-slot-03-eu
$peak = docker exec $slot cat /sys/fs/cgroup/memory.peak
$oom = docker inspect --format "{{.State.OOMKilled}} {{.RestartCount}}" $slot
Write-Output "ONT-17: ontop-slot-03-eu memory.peak=$peak bytes, limit 1073741824; OOMKilled and restarts: $oom"
if (-not $peak -or [int64]$peak -ge 1073741824 -or $oom -ne "false 0") { Write-Output "ONT-17: FAILED"; $code = 1 }
else { Write-Output "ONT-17: passed" }
docker stop -t 30 $slot | Out-Null
$stopped = docker inspect --format "{{.State.ExitCode}}" $slot
Write-Output "Stop: ontop-slot-03-eu exit code $stopped"
if ($stopped -ne "0") { $code = 1 }
docker compose -p $project -f $file --profile test down --volumes --remove-orphans
exit $code
