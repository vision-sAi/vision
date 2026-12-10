# Install Vision on Windows, or update an install made with this script:
#
#   irm https://raw.githubusercontent.com/vision-sAi/vision/master/install.ps1 | iex
#
# It fetches Vision into ~\.local\share\vision\app, makes its own Python environment there (with uv, which it
# installs first if you don't have it), and puts a `vision` command in ~\.local\bin, adding that to your user
# PATH if it isn't there. Nothing else is installed system-wide and nothing else needs an administrator. The folders are
# the same ones Vision uses on Linux and macOS.
#
#   VISION_HOME     where to put it (default ~\.local\share\vision\app)
#   VISION_BRANCH   the branch to install (default master)
#   VISION_NO_MODIFY_PATH=1  don't touch your user PATH
#   VISION_INSTALL_GIT  1 installs Git for Windows when it is missing, 0 doesn't; unset, it asks
$ErrorActionPreference = 'Stop'

$repo = if ($env:VISION_REPO) { $env:VISION_REPO } else { 'https://github.com/vision-sAi/vision' }
$branch = if ($env:VISION_BRANCH) { $env:VISION_BRANCH } else { 'master' }
$dest = if ($env:VISION_HOME) { $env:VISION_HOME } else { Join-Path $HOME '.local\share\vision\app' }
$bin = Join-Path $HOME '.local\bin'

function Step($text) { Write-Host "* $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "  ok  $text" -ForegroundColor Green }
# throw, not exit: under `irm | iex` an exit closes the user's PowerShell window, and the reason with it
function Die($text) { throw "Vision's install stopped: $text" }
# what was installed since this terminal opened (Git, say) is on the saved PATH, not on this one's
function AddSavedPath {
    $saved = 'Machine', 'User' | ForEach-Object { [Environment]::GetEnvironmentVariable('PATH', $_) }
    $env:PATH = (@($env:PATH) + $saved | Where-Object { $_ }) -join ';'
}
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

Step 'Installing Vision'

# uv: Vision's Python and packages come through it, so no system Python is needed
$env:PATH = "$bin;$env:PATH"
if (-not (Have 'uv')) {
    Write-Host '  Getting uv (the Python package manager Vision uses)...'
    # In its own PowerShell, as uv's docs say: its installer refuses Windows' default script policy
    powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null
    if ($LASTEXITCODE) { Die "Couldn't install uv. See https://docs.astral.sh/uv/ and run this again." }
    if (-not (Have 'uv')) { Die "uv installed, but it isn't in $bin. Open a new terminal and run this again." }
}
Ok (uv --version)

# Git, when it is missing and wanted: updates come through it, and Claude Code needs it too. Asked first, as
# it is the one thing here that isn't only Vision's; with nobody to ask (the desktop app, a script) it is left
if (-not (Have 'git')) { AddSavedPath }
if (-not (Have 'git') -and (Have 'winget')) {
    $want = $env:VISION_INSTALL_GIT
    if (-not $want -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
        Write-Host '  Git for Windows is missing. Vision updates itself with it, and Claude Code needs it to run commands.'
        $want = if ((Read-Host '  Install Git now? Windows may ask for permission [Y/n]') -match '^\s*n') { '0' } else { '1' }
    }
    if ($want -eq '1') {
        Write-Host '  Installing Git for Windows...'
        winget install --id Git.Git --exact --source winget --silent --disable-interactivity --accept-package-agreements --accept-source-agreements
        AddSavedPath
        if (Have 'git') { Ok (git --version) } else { Write-Host '  Git couldn''t be installed; going on without it.' -ForegroundColor Yellow }
    }
}

# the code: a git checkout when git is here (so an update is a pull), a tarball otherwise
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$empty = -not (Get-ChildItem -Force $dest | Select-Object -First 1)
if ((Have 'git') -and (Test-Path (Join-Path $dest '.git'))) {
    # an install from when the clone below was one commit deep: the rest of its history, once, so
    # Vision can count its commits for its version (a few MB; failing changes nothing but the number)
    if ((git -C $dest rev-parse --is-shallow-repository) -eq 'true') { git -C $dest fetch --quiet --unshallow }
    git -C $dest pull --quiet --ff-only
    if ($LASTEXITCODE) { Die "Couldn't update $dest (local changes?). Fix it there, or remove it and run this again." }
} elseif ((Have 'git') -and $empty) {
    git clone --quiet --single-branch --branch $branch $repo $dest
    if ($LASTEXITCODE) { Die "Couldn't download Vision from $repo." }
} else {
    if (Have 'git') {
        # installed before git was here: make it the checkout it would have been, or it can never count its
        # version or see an update. The history is fetched beside it and moved in last, so trouble on the
        # way leaves no half-made .git behind, and the tarball below still updates it
        $history = "$dest.git-$PID"
        git clone --quiet --single-branch --branch $branch --no-checkout $repo $history
        if (-not $LASTEXITCODE) {
            git "--git-dir=$history\.git" "--work-tree=$dest" reset --quiet --hard
            if (-not $LASTEXITCODE) { Move-Item -Force -LiteralPath "$history\.git" -Destination (Join-Path $dest '.git') }
        }
        if (Test-Path -LiteralPath $history) { Remove-Item -Recurse -Force -LiteralPath $history }
    }
    if (-not (Test-Path (Join-Path $dest '.git'))) {
        $tmp = Join-Path ([IO.Path]::GetTempPath()) "vision-$PID.tar.gz"
        try { Invoke-WebRequest "$repo/archive/refs/heads/$branch.tar.gz" -OutFile $tmp -UseBasicParsing }
        catch { Die "Couldn't download Vision from $repo." }
        tar -xzf $tmp -C $dest --strip-components=1
        $code = $LASTEXITCODE
        Remove-Item -Force $tmp
        if ($code) { Die "Couldn't unpack Vision into $dest." }
    }
}
Ok "Vision is in $dest"

# its environment: the serve extra too, as the desktop app talks to `vision serve`
Write-Host '  Setting up its Python environment...'
$python = Join-Path $dest '.venv\Scripts\python.exe'
# a voice build that `vision voice setup` added earlier: kept, and brought up to date below
$voice = ''
if (Test-Path $python) {
    $had = @(uv pip list --python $python --format freeze --quiet)
    if ($had -match '^nvidia-cublas-cu12==') { $voice = 'voice-nvidia' } elseif ($had -match '^torch==') { $voice = 'voice-cpu' }
}
uv sync --project $dest --frozen --inexact --python 3.12 --extra serve --quiet  # --inexact: never removes the voice
if ($LASTEXITCODE) { Die "Setup failed. The lines above say why; run this again once it's fixed." }
if ($voice) {
    # on its own, and allowed to fail: Windows won't replace a library that a running Vision has loaded
    uv sync --project $dest --frozen --inexact --python 3.12 --extra serve --extra $voice --quiet
    if ($LASTEXITCODE) {
        Write-Host '  The voice couldn''t be updated. Close Vision (and its background service), then run: vision voice setup' -ForegroundColor Yellow
    }
}

# the `vision` command; -P, as in bin/vision: never import a `vision` folder from the current directory
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Set-Content -Encoding Ascii -Path (Join-Path $bin 'vision.cmd') -Value "@`"$python`" -P -m vision %*"
Ok "vision command in $bin"

$note = ''
$userPath = [Environment]::GetEnvironmentVariable('PATH', 'User')
if (($userPath -split ';') -notcontains $bin) {
    if ($env:VISION_NO_MODIFY_PATH) {
        $note = "Add $bin to your PATH to run it."
    } else {
        [Environment]::SetEnvironmentVariable('PATH', "$bin;$userPath", 'User')
        $note = 'Open a new terminal first, so it finds the command.'
    }
}

if (-not (Have 'git')) {
    Write-Host '  Claude Code and Vision''s shell tool need Git for Windows, and without it Vision can''t tell when it is' -ForegroundColor Yellow
    Write-Host '  out of date. Get it from https://git-scm.com, then in a new terminal run: vision upgrade' -ForegroundColor Yellow
}
Write-Host ''
Write-Host 'Done. Start it with:  vision'
if ($note) { Write-Host $note }
