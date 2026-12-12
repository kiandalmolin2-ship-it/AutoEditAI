# Builds dist\AutoEditAI-Setup-1.2.1.exe with Inno Setup 6 (Windows only).
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { winget install --id JRSoftware.InnoSetup -e --silent; }
& $iscc (Join-Path $PSScriptRoot "AutoEditAI.iss")
