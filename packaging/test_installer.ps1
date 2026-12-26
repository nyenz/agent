# Installs the real setup file on this Windows machine and uses it the way a person would. Stops at the first problem.
$ErrorActionPreference = "Stop"
function Check($ok, $what) { if (-not $ok) { throw "FAILED: $what" }; Write-Host "OK: $what" }
# Start a program and give back its exit code. Never waits for ever: after the limit it says what was still running.
function Run($file, $arguments, $seconds = 240) {
  $p = Start-Process $file -ArgumentList $arguments -PassThru; $null = $p.Handle
  if (-not $p.WaitForExit($seconds * 1000)) {
    Get-CimInstance Win32_Process | Where-Object { $_.Name -match "Nyenz|FanOut|unins|llama|_setup|\.tmp" } | ForEach-Object { Write-Host "STILL RUNNING: $($_.ProcessId) parent $($_.ParentProcessId) $($_.CommandLine)" }
    Get-ChildItem "$env:NYENZ_AGENT_HOME\logs\agent.log" -ErrorAction SilentlyContinue | Get-Content -Tail 40 | Write-Host
    throw "FAILED: $file $arguments did not finish in $seconds seconds"
  }
  $p.ExitCode
}
function Setup($file) { Run $file @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") }
$setup = (Get-ChildItem dist\FanOut-Setup-*.exe | Select-Object -First 1).FullName
$dir = "$env:LOCALAPPDATA\Programs\FanOut"; $app = "$dir\NyenzAgent.exe"
$env:NYENZ_AGENT_HOME = "$env:RUNNER_TEMP\agent-data"

# the old version (0.2.x, called FanOut) is replaced and its data is left alone
New-Item -ItemType Directory -Force $dir, "$env:APPDATA\FanOut\results" | Out-Null
"old" | Set-Content "$dir\FanOut.exe"; "my answer" | Set-Content "$env:APPDATA\FanOut\results\a.md"
$menu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"; $desk = [Environment]::GetFolderPath("Desktop")
"old" | Set-Content "$menu\Nyenz Agent.lnk"; "old" | Set-Content "$desk\Nyenz Agent.lnk"
Check ((Setup $setup) -eq 0) "installs without questions over the old version"
Check (Test-Path $app) "the program is there"
Check (-not (Test-Path "$dir\FanOut.exe")) "the old program is gone"
Check ((Get-Content "$env:APPDATA\FanOut\results\a.md") -eq "my answer") "old answers are untouched"
Check (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Nyenz Automation Agent.lnk") "Start menu shortcut"
Check (Test-Path (Join-Path ([Environment]::GetFolderPath("Desktop")) "Nyenz Automation Agent.lnk")) "Desktop shortcut"
Check (-not ((Test-Path "$menu\Nyenz Agent.lnk") -or (Test-Path "$desk\Nyenz Agent.lnk"))) "no shortcut with the old name is left"
Check ((Get-Item $app).VersionInfo.FileDescription -eq "Nyenz Automation Agent") "Windows shows the new name for the program"
$list = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*" | Where-Object DisplayName -like "*Nyenz*"
Check (@($list).Count -eq 1 -and $list.DisplayName -eq "Nyenz Automation Agent") "one entry in the Apps list, with the new name"
Check ((Run $app "--self-test" 120) -eq 0) "the installed app passes its own test"

$speech = "$PWD\ci-models\speech\ggml-small-q5_1.bin"
if (Test-Path $speech) {
  & "$PSScriptRoot\speak.ps1" "$env:RUNNER_TEMP\said.wav"
  $code = Run $app @("--write-down", "$env:RUNNER_TEMP\said.wav", $speech, "$env:RUNNER_TEMP\words.json", "Notepad") 120
  if ($code -ne 0) { Get-Content "$env:RUNNER_TEMP\words.error" -ErrorAction SilentlyContinue | Write-Host }
  Check ($code -eq 0) "the installed app can write down speech"
  $words = Get-Content "$env:RUNNER_TEMP\words.json" -Raw; Write-Host $words
  Check ($words -match "notepad" -and $words -match "milk") "and the words are right"
}

# the real window, every page
$env:NYENZ_AGENT_CI = "$env:RUNNER_TEMP\probe.json"; $env:NYENZ_AGENT_CI_SHOTS = "$PWD\shots"
$p = Start-Process $app -PassThru
Check ($p.WaitForExit(240000)) "the window opens, shows its pages and closes fully"
$seen = Get-Content $env:NYENZ_AGENT_CI -Raw; Write-Host $seen
$seen = $seen | ConvertFrom-Json
Check ($seen.ready -and $seen.pages.Count -eq 8 -and -not $seen.error) "all eight pages drew in the real window"
Check $seen.inside "the whole window is on the screen, nothing under the taskbar"
Check ($seen.sleeps -and $seen.wakes) "it rests while minimised and is up to date again at once"
Check ($seen.bar.box -and $seen.bar.minimised -and $seen.bar.state -eq "ready") "Show me once: the app steps aside and the small bar shows"
Check ($seen.bar.started -eq "on" -and $seen.bar.kept_front) "its Start works and the other window keeps the keyboard"
Check ($seen.bar.dragged -and $seen.bar.dragged[0] -lt -150 -and $seen.bar.dragged[1] -lt -100) "it can be dragged"
Check ($seen.bar.gone -and $seen.bar.back) "after Stop the bar is gone and the app is back"
Get-Process notepad -ErrorAction SilentlyContinue | Stop-Process
Remove-Item Env:NYENZ_AGENT_CI, Env:NYENZ_AGENT_CI_SHOTS
Check (-not (Get-Process llama-server -ErrorAction SilentlyContinue)) "no engine is left running"

& "$PSScriptRoot\measure.ps1"
$env:NYENZ_AGENT_HOME = "$env:RUNNER_TEMP\agent-data"

# an update while the app is open keeps everything
"keep me" | Set-Content "$env:NYENZ_AGENT_HOME\marker.txt"
Start-Process $app "--background"; Start-Sleep 6
Check (Get-Process NyenzAgent -ErrorAction SilentlyContinue) "it runs in the background without a window"
Check ((Setup $setup) -eq 0) "updates over the open app"
Check ((Run $app "--self-test" 120) -eq 0) "works after the update"
Check ((Get-Content "$env:NYENZ_AGENT_HOME\marker.txt") -eq "keep me") "data kept through the update"

# a broken update goes back to the version that works
"the version that works" | Set-Content "$dir\which.txt"
Remove-Item "$dir\which.txt.new" -ErrorAction SilentlyContinue
$env:NYENZ_AGENT_FAIL_SELF_TEST = "1"
Setup $setup | Out-Null
Remove-Item Env:NYENZ_AGENT_FAIL_SELF_TEST
Check (Test-Path "$dir\update-went-back.txt") "a new version that fails its test is taken back"
Check ((Run $app "--self-test" 120) -eq 0) "the old version works again"
Check ((Get-Content "$env:NYENZ_AGENT_HOME\marker.txt") -eq "keep me") "data kept through the failed update"
Remove-Item "$dir\update-went-back.txt"
$env:NYENZ_AGENT_FAIL_SELF_TEST = "hang"
Setup $setup | Out-Null
Remove-Item Env:NYENZ_AGENT_FAIL_SELF_TEST
Check (Test-Path "$dir\update-went-back.txt") "a new version that gets stuck is taken back too"
Check ((Run $app "--self-test" 120) -eq 0) "and the old version works"

Run "$dir\unins000.exe" @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") | Out-Null
for ($i = 0; $i -lt 60 -and (Test-Path $app); $i++) { Start-Sleep 1 }
Check (-not (Test-Path $app)) "uninstall removes the program"
Check (Test-Path "$env:NYENZ_AGENT_HOME\marker.txt") "uninstall keeps your data"
Write-Host "ALL INSTALLER CHECKS PASSED"
