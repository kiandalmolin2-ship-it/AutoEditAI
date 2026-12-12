<#
.SYNOPSIS  AutoEdit AI entfernen. Benutzerdaten (Profile, Backups, Cache) bleiben erhalten,
           ausser -RemoveUserData wird angegeben. Resolve-Projekte und Medien werden nie angetastet.
#>
param([switch]$RemoveUserData)
$ErrorActionPreference = "Continue"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Write-Host "Bitte als Administrator ausführen." -ForegroundColor Red; exit 1 }
$uk = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AutoEditAI"
$installDir = (Get-ItemProperty $uk -ErrorAction SilentlyContinue).InstallLocation
if (-not $installDir) { $installDir = $PSScriptRoot }
Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$installDir*" } | Stop-Process -Force
$plugin = Join-Path $env:ProgramData "Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins\AutoEdit AI"
if (Test-Path $plugin) { Remove-Item $plugin -Recurse -Force; Write-Host "Plugin entfernt." }
foreach ($d in "app", "venv", "python", "ffmpeg") {
  $p = Join-Path $installDir $d
  if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Remove-Item (Join-Path $installDir "selfcheck.json") -ErrorAction SilentlyContinue
Remove-Item $uk -Recurse -ErrorAction SilentlyContinue
if ($RemoveUserData) {
  Remove-Item (Join-Path $env:LOCALAPPDATA "AutoEditAI") -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host "Benutzerdaten entfernt."
} else {
  Write-Host "Benutzerdaten (Profile, Backups, Modelle) bleiben in $env:LOCALAPPDATA\AutoEditAI."
}
Write-Host "AutoEdit AI wurde deinstalliert." -ForegroundColor Green
Start-Sleep -Seconds 1
Remove-Item $installDir -Recurse -Force -ErrorAction SilentlyContinue
