# music-cli installer for Windows (PowerShell / Windows Terminal).
# Usage (from the repo folder):  powershell -ExecutionPolicy Bypass -File .\install.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

$haveWinget = Have winget
$tools = @(
    @{ cmd = "mpv";    id = "shinchiro.mpv";  why = "plays the audio" },
    @{ cmd = "ffmpeg"; id = "Gyan.FFmpeg";    why = "visualizer, downloads" },
    @{ cmd = "deno";   id = "DenoLand.Deno";  why = "lets yt-dlp read YouTube" }
)
foreach ($t in $tools) {
    if (Have $t.cmd) { continue }
    if ($t.cmd -eq "deno" -and ((Have node) -or (Have bun))) { continue }
    if ($haveWinget) {
        Write-Host "Installing $($t.cmd) ($($t.why))..."
        winget install -e --id $t.id --accept-source-agreements --accept-package-agreements
    } else {
        Write-Host "Please install $($t.cmd) ($($t.why)), e.g. with scoop:  scoop install $($t.cmd)"
    }
}

$py = $null
if (Have py) { $py = "py" } elseif (Have python) { $py = "python" }
if (-not $py) {
    if ($haveWinget) {
        winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
        $py = "py"
    } else {
        throw "Python 3 isn't installed. Get it from https://www.python.org/downloads/ and run this again."
    }
}

$root = Join-Path $env:LOCALAPPDATA "music-cli"
$venv = Join-Path $root "venv"
Write-Host "Creating the app's Python environment in $venv..."
& $py -m venv $venv
& "$venv\Scripts\python.exe" -m pip install -q -U pip
& "$venv\Scripts\python.exe" -m pip install -q -U ".[full]"

# a small launcher in a folder that is already on PATH
$shim = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\music.cmd"
"@echo off`r`n`"$venv\Scripts\music.exe`" %*" | Set-Content -Encoding ASCII $shim

Write-Host ""
Write-Host "Done. Open a NEW terminal (so it sees the new programs), then try:"
Write-Host "  music doctor"
Write-Host "  music kesariya"
