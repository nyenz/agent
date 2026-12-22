# Builds dist\FanOut-Setup-<version>.exe and its .sha256.  Run from the repo root:  pwsh packaging/build_windows.ps1
$ErrorActionPreference = "Stop"
$version = (Select-String -Path nyenz_agent\__init__.py -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
if ($env:FORCE_VERSION) { $version = $env:FORCE_VERSION }
Write-Host "Building Nyenz Automation Agent $version"
if (-not (Test-Path dist-engine\llama-server.exe)) { python packaging/get_engine.py; if ($LASTEXITCODE) { throw "engine" } }
python -c "import comtypes.client; comtypes.client.GetModule('UIAutomationCore.dll')"
if (-not (Test-Path dist\NyenzAgent\NyenzAgent.exe)) { python -m PyInstaller --noconfirm packaging/windows.spec; if ($LASTEXITCODE) { throw "PyInstaller" } }
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { choco install innosetup -y --no-progress | Out-Null }
& $iscc /Q "/DAppVersion=$version" packaging\agent.iss
if ($LASTEXITCODE) { throw "Inno Setup" }
$setup = "dist\FanOut-Setup-$version.exe"
"$((Get-FileHash $setup -Algorithm SHA256).Hash.ToLower())  FanOut-Setup-$version.exe" | Set-Content -NoNewline -Encoding ascii "$setup.sha256"
# the same file under the app's own name, for people; installed apps look for the FanOut-Setup name
Copy-Item $setup "dist\Nyenz-Automation-Agent-Setup-$version.exe"
$mb = [math]::Round((Get-Item $setup).Length / 1MB); $folder = [math]::Round((Get-ChildItem dist\NyenzAgent -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "SIZE: installer $mb MB, installed $folder MB"
