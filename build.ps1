<#
  Builds a standalone AutoTrace.exe with PyInstaller.

    .\build.ps1             # single file  -> dist\AutoTrace.exe
    .\build.ps1 -OneDir     # folder build -> dist\AutoTrace\AutoTrace.exe (starts faster)
    .\build.ps1 -SkipTests
#>
param(
    [switch]$OneDir,
    [switch]$SkipTests
)
# PyInstaller/pip write progress to stderr; Windows PowerShell 5.1 would treat that as an error under "Stop".
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    py -3 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
}
$py = ".\.venv\Scripts\python.exe"

if (-not (Test-Path "assets\icon.ico")) { & $py assets\generate_icons.py }

if (-not $SkipTests) {
    Write-Host "Running unit tests..." -ForegroundColor Cyan
    & $py -m pytest tests -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
}

if ($OneDir) { $env:AUTOTRACE_ONEDIR = "1" } else { Remove-Item Env:\AUTOTRACE_ONEDIR -ErrorAction SilentlyContinue }
Write-Host "Building..." -ForegroundColor Cyan
& $py -m PyInstaller AutoTrace.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$out = if ($OneDir) { "dist\AutoTrace\AutoTrace.exe" } else { "dist\AutoTrace.exe" }
Write-Host "`nDone: $out" -ForegroundColor Green
