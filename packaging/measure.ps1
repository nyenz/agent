# How heavy is the installed app when it has nothing to do? Counts the program and its window (WebView2) together.
$ErrorActionPreference = "Stop"
$app = "$env:LOCALAPPDATA\Programs\FanOut\NyenzAgent.exe"; $env:NYENZ_AGENT_HOME = "$env:RUNNER_TEMP\agent-data"
function Family($root) {
  $all = Get-CimInstance Win32_Process; $ids = @($root)
  do { $n = $ids.Count; $ids = @($ids + ($all | Where-Object { $ids -contains $_.ParentProcessId }).ProcessId | Select-Object -Unique) } while ($ids.Count -gt $n)
  Get-Process -Id $ids -ErrorAction SilentlyContinue
}
function Weigh($what, $arguments, $limit) {
  $p = if ($arguments) { Start-Process $app $arguments -PassThru } else { Start-Process $app -PassThru }
  Start-Sleep 25
  $a = Family $p.Id; $own1 = ($a | Where-Object Id -eq $p.Id).CPU; $cpu1 = ($a | Measure-Object CPU -Sum).Sum; $t = Get-Date
  Start-Sleep 40
  $b = Family $p.Id; $own2 = ($b | Where-Object Id -eq $p.Id).CPU; $cpu2 = ($b | Measure-Object CPU -Sum).Sum; $s = ((Get-Date) - $t).TotalSeconds
  $load = 100 * ($cpu2 - $cpu1) / $s; $mb = ($b | Measure-Object PrivateMemorySize64 -Sum).Sum / 1MB
  Write-Host ("WEIGHT {0}: {1:n2}% of one core (program {2:n2}%), {3:n0} MB in {4} processes" -f $what, $load, (100 * ($own2 - $own1) / $s), $mb, @($b).Count)
  $b | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep 3
  if ($limit -and $load -gt $limit) { throw "FAILED: $what uses $load% of a core while it has nothing to do (limit $limit%)" }
}
Weigh "window open, nothing to do" "" $env:LIMIT_OPEN
Weigh "in the background, nothing to do" "--background" $env:LIMIT_BACKGROUND
