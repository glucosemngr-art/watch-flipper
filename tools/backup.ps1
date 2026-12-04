# Copies the encrypted data branch into a dated folder (e.g. on Z:). Keeps the newest 30 copies.
# Usage: powershell -ExecutionPolicy Bypass -File tools\backup.ps1 -Repo yourname/watch-flipper -Dest Z:\watch-flipper-backup
param(
  [Parameter(Mandatory = $true)][string]$Repo,
  [Parameter(Mandatory = $true)][string]$Dest,
  [int]$Keep = 30
)
$ErrorActionPreference = "Stop"
$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
$target = Join-Path $Dest $stamp
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
git clone --quiet --depth 1 --branch data "https://github.com/$Repo.git" $target
if ($LASTEXITCODE -ne 0) { throw "Could not download the data branch of $Repo" }
Remove-Item -Recurse -Force (Join-Path $target ".git")
Get-ChildItem $Dest -Directory | Sort-Object Name -Descending | Select-Object -Skip $Keep | Remove-Item -Recurse -Force
Write-Output "Backed up to $target"
