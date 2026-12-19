# music-cli installer for Windows (PowerShell / Windows Terminal).
#
# Works either way:
#   from a downloaded copy of the repo:  powershell -ExecutionPolicy Bypass -File .\install.ps1
#   on its own, straight from GitHub:    irm https://raw.githubusercontent.com/kae432721-coder/music-cli/main/install.ps1 | iex
$ErrorActionPreference = "Stop"
$Zip = "https://github.com/kae432721-coder/music-cli/archive/refs/heads/main.zip"

function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }
# mpv's own installer (winget's shinchiro.mpv) doesn't add mpv to PATH, so look where installers put it
function Find-Mpv {
    $c = Get-Command mpv.exe -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $keys = @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
              'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
              'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*')
    $entries = Get-ItemProperty $keys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -match 'mpv' -and $_.DisplayName -notmatch 'mpv\.net' }
    foreach ($e in $entries) {
        foreach ($d in @($e.InstallLocation, (($e.DisplayIcon -replace '"', '') -replace ',\s*-?\d+$', ''))) {
            if (-not $d) { continue }
            if ($d -like '*.exe') { $d = Split-Path $d }
            $p = Join-Path $d 'mpv.exe'
            if (Test-Path $p) { return $p }
        }
    }
    foreach ($b in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, (Join-Path $env:LOCALAPPDATA 'Programs'))) {
        if (-not $b -or -not (Test-Path $b)) { continue }
        $hit = Get-ChildItem -Path $b -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match 'mpv' -and $_.Name -notmatch 'mpv\.net' } |
            ForEach-Object { Join-Path $_.FullName 'mpv.exe' } | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($hit) { return $hit }
    }
    return $null
}

function Fail($msg) { throw "Install stopped: $msg" }  # throw, not exit: exit would close a piped-in session

$here = $PSScriptRoot
if (-not $here) { $here = (Get-Location).Path }
if (Test-Path (Join-Path $here "pyproject.toml")) {
    $source = $here + "[full]"
    Write-Host "Installing music-cli from $here"
} else {
    $source = "music-cli[full] @ $Zip"
    Write-Host "Installing music-cli from GitHub"
}

# --- programs music-cli uses
$haveWinget = Have winget
$tools = @(
    @{ cmd = "mpv";    id = "shinchiro.mpv";  why = "plays the audio" },
    @{ cmd = "ffmpeg"; id = "Gyan.FFmpeg";    why = "visualizer, downloads" },
    @{ cmd = "deno";   id = "DenoLand.Deno";  why = "lets yt-dlp read YouTube" }
)
foreach ($t in $tools) {
    if ($t.cmd -eq "mpv") {
        $m = Find-Mpv
        if ($m) { Write-Host "mpv: $m"; continue }
    }
    if (Have $t.cmd) { continue }
    if ($t.cmd -eq "deno" -and ((Have node) -or (Have bun))) { continue }
    if ($haveWinget) {
        Write-Host "Installing $($t.cmd) ($($t.why))..."
        winget install -e --id $t.id --accept-source-agreements --accept-package-agreements
        $ok = ($LASTEXITCODE -eq 0)
        if ($t.cmd -eq "mpv") { $m = Find-Mpv; $ok = [bool]$m; if ($m) { Write-Host "mpv: $m" } }
        if (-not $ok) { Write-Host "  winget couldn't install $($t.cmd); install it yourself later (music doctor will remind you)." -ForegroundColor Yellow }
    } else {
        Write-Host "Please install $($t.cmd) ($($t.why)), e.g. with scoop:  scoop install $($t.cmd)" -ForegroundColor Yellow
    }
}

# --- Python
$py = $null
if (Have py) { $py = "py" } elseif (Have python) { $py = "python" }
if (-not $py) {
    if (-not $haveWinget) { Fail "Python 3 isn't installed. Get it from https://www.python.org/downloads/ and run this again." }
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    $py = "py"
    if (-not (Have py)) { Fail "Python was just installed. Open a new terminal and run this installer again." }
}

# --- the app, in its own Python environment
$root = Join-Path $env:LOCALAPPDATA "music-cli"
$venv = Join-Path $root "venv"
$vpy = Join-Path $venv "Scripts\python.exe"
Write-Host "Setting up the app's Python environment in $venv..."
if (-not (Test-Path $vpy)) {
    & $py -m venv $venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $vpy)) { Fail "couldn't create the Python environment." }
}
& $vpy -m pip install -q -U pip
& $vpy -m pip install -U $source
if ($LASTEXITCODE -ne 0) { Fail "pip couldn't install music-cli (see the message above)." }
# pip skips a package whose version didn't change, so always put the newest app code in place
& $vpy -m pip install -q --force-reinstall --no-deps $source
if ($LASTEXITCODE -ne 0) { Fail "pip couldn't update music-cli (see the message above)." }
& $vpy -m music_cli --version

# --- a small launcher in a folder that is already on PATH
$shim = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\music.cmd"
"@echo off`r`n`"$venv\Scripts\music.exe`" %*" | Set-Content -Encoding ASCII $shim

Write-Host ""
Write-Host "Done. Open a NEW terminal (so it sees the new programs), then try:" -ForegroundColor Green
Write-Host "  music doctor"
Write-Host "  music kesariya"
