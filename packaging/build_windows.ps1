# Build the Windows release artifact.
#
#     powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
#     powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Version 0.1.0
#
# What it does, in order: create (or reuse) a virtual environment in .venv,
# install the GUI requirements plus PyInstaller, and hand over to
# packaging/make_release.py - which builds the C++ core with CMake, freezes the
# GUI, runs the bundle's --selftest and writes
# releases\v<version>\windows\MarineOperability-<version>-win-portable.zip and,
# when Inno Setup 6 is installed, MarineOperability-<version>-win-installer.exe
# beside it.
#
# Everything this needs is installed into .venv, so nothing is added to the
# machine's own Python.
param(
    [string]$Version = "",
    [switch]$OneFile,
    [switch]$NoBuildCore,
    [switch]$SkipSelftest
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "creating $root\.venv"
    $base = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $base) {
        throw "python was not found on PATH - install Python 3.10+ first"
    }
    & $base -m venv (Join-Path $root ".venv")
}

Write-Host "installing the build requirements into .venv"
& $python -m pip install --upgrade pip --quiet
& $python -m pip install --quiet -r (Join-Path $root "gui\requirements.txt") pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

$arguments = @((Join-Path $root "packaging\make_release.py"))
if ($Version)     { $arguments += @("--version", $Version) }
if ($OneFile)     { $arguments += "--onefile" }
if ($NoBuildCore) { $arguments += "--no-build-core" }
if ($SkipSelftest) { $arguments += "--skip-selftest" }

& $python @arguments
exit $LASTEXITCODE
