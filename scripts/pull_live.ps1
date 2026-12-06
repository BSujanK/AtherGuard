<#
.SYNOPSIS
  Copies the days the GitHub Actions run published into the local data\live, so the local dashboard shows them.

.DESCRIPTION
  Finds the newest finished day (one with a run.json) in the live directory and asks the private Hugging Face dataset
  for every finished day after it (scripts\cloud_state.py pull-live). A day is copied whole and renamed into place, so
  the dashboard never reads half a day. Nothing is registered with the Task Scheduler.

  Needs the user environment variables HF_TOKEN and AETHERGUARD_STATE_REPO (<user>/<dataset>) and a Python with the
  `cloud` extra:  pip install -e ".[cloud]"

.PARAMETER LiveDir  The directory that receives the days (default: data\live of this repository).
.PARAMETER Python   The interpreter that runs cloud_state.py (default: .venv\Scripts\python.exe of this repository).
#>
[CmdletBinding()]
param(
    [string]$LiveDir,
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$Project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $LiveDir) { $LiveDir = Join-Path $Project 'data\live' }
if (-not $Python) { $Python = Join-Path $Project '.venv\Scripts\python.exe' }
foreach ($name in 'HF_TOKEN', 'AETHERGUARD_STATE_REPO') {
    if (-not [Environment]::GetEnvironmentVariable($name)) { throw "Set the environment variable $name." }
}
if (-not (Test-Path $Python)) { throw "Interpreter not found: $Python" }

$newest = $null
if (Test-Path $LiveDir) {
    $newest = Get-ChildItem -Path $LiveDir -Directory |
        Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' -and (Test-Path (Join-Path $_.FullName 'run.json')) } |
        Sort-Object Name | Select-Object -Last 1 -ExpandProperty Name
}
$arguments = @((Join-Path $PSScriptRoot 'cloud_state.py'), 'pull-live', '--live-dir', $LiveDir)
if ($newest) { $arguments += @('--since', $newest) }
& $Python @arguments
exit $LASTEXITCODE
