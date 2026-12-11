param([int]$Repeats = 5)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
& "$PSScriptRoot/build_phase2.ps1"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
python scripts/test_phase2.py
if ($LASTEXITCODE -ne 0) { throw 'Integration checks failed' }
python scripts/phase2.py --repeats $Repeats
if ($LASTEXITCODE -ne 0) { throw 'Experiments failed' }
python scripts/report_phase2.py
if ($LASTEXITCODE -ne 0) { throw 'Report generation failed' }
