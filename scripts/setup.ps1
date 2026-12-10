# Add the voice to a Vision checkout on Windows: its packages, then its speech models. `vision voice setup`
# runs this after asking; by hand:
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 [-Voice auto|nvidia|cpu]
#
# auto (the default) takes the NVIDIA build when there is an NVIDIA card. The cpu build speaks several times
# slower than real time. Running it again updates what is there.
param([ValidateSet('auto', 'nvidia', 'cpu')][string]$Voice = 'auto')
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
function Say($text) { Write-Host "vision setup: $text" }

$env:PATH = "$env:PATH;$(Join-Path $HOME '.local\bin')"  # where uv's installer puts it, on PATH or not
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Say 'uv (the Python package manager Vision uses) is required: https://docs.astral.sh/uv/getting-started/installation/'
    exit 1
}

$gpu = ''
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $gpu = @(nvidia-smi --query-gpu=name --format=csv,noheader)[0]
    if ($LASTEXITCODE) { $gpu = '' }
}
if ($Voice -eq 'auto') { $Voice = if ($gpu) { 'nvidia' } else { 'cpu' } }
if ($Voice -eq 'nvidia' -and -not $gpu) {
    Say 'no NVIDIA GPU was found: the voice will fall back to the CPU and the CUDA libraries go unused.'
}

Say "installing the $Voice voice build"
uv sync --project $root --frozen --inexact --python 3.12 --extra "voice-$Voice"
if ($LASTEXITCODE) {
    Say "that didn't finish. If it says a file is in use, close Vision (and its background service) and run this again."
    exit 1
}

if ($Voice -eq 'cpu') {
    # --inexact left an NVIDIA build's libraries behind, and nothing uses them now
    $stale = @(uv pip list --python $python --format freeze --quiet | ForEach-Object { ($_ -split '==')[0] } | Where-Object { $_ -like 'nvidia-*' })
    if ($stale) {
        Say 'removing the CUDA libraries the NVIDIA build left behind'
        uv pip uninstall --python $python @stale
    }
}

Say 'fetching the speech models (vision setup)'
& $python -P -m vision setup
exit $LASTEXITCODE
