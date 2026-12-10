# Start (or resume) an experiment as a detached background process on Windows.
# The process survives closing VS Code and the terminal; the runner resumes from the
# results store, so running this again after a stop or reboot continues where it ended.
# The runner itself refuses to start when `tb env doctor` fails (ADR 0024).
#
# Usage (PowerShell, from the repository root):
#   scripts/run_detached.ps1 -Spec experiments/e0r_dev_retiming.yaml
#   scripts/run_detached.ps1 -Spec experiments/e3_ablations.yaml
# Progress:  uv run python -m triagebench experiment status --spec <spec>
# Log:       data/logs/<spec name>-<UTC time>.log
# Stop:      Stop-Process -Id <pid printed below>   (finished pairs are kept)
param(
    [Parameter(Mandatory = $true)][string]$Spec
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Spec)) { throw "spec not found: $Spec" }
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "data/logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$name = [IO.Path]::GetFileNameWithoutExtension($Spec)
$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$log = Join-Path $logs "$name-$stamp.log"
$err = Join-Path $logs "$name-$stamp.err.log"
$process = Start-Process -FilePath "uv" `
    -ArgumentList @("run", "python", "-m", "triagebench", "experiment", "run", "--spec", $Spec) `
    -WorkingDirectory $root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $log -RedirectStandardError $err
Write-Output "started $name as pid $($process.Id)"
Write-Output "log: $log"
