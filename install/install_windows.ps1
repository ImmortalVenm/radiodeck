# RadioDeck installer for Windows 10/11.
# Run via install_windows.bat (double-click) or:
#   powershell -ExecutionPolicy Bypass -File install\install_windows.ps1 [-SkipTools] [-NoShortcut] [-ToolsOnly]
# -ToolsOnly: only download the decoder programs (used by RadioDeck-Setup.exe, which already
#             contains everything else).
param([switch]$SkipTools, [switch]$NoShortcut, [switch]$ToolsOnly)

$ErrorActionPreference = "Stop"
$AppDir = Split-Path -Parent $PSScriptRoot
$BinDir = Join-Path $AppDir "bin"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Say($t)  { Write-Host "`n==> $t" -ForegroundColor Cyan }
function Warn($t) { Write-Host "[!] $t" -ForegroundColor Yellow }

if (-not $ToolsOnly) {
    # ---------- Python ----------
    Say "Checking Python 3.9+"
    $py = $null
    foreach ($c in @("py -3", "python")) {
        try {
            $v = Invoke-Expression "$c -c `"import sys; print(sys.version_info[:2] >= (3,9))`"" 2>$null
            if ($v -eq "True") { $py = $c; break }
        } catch {}
    }
    if (-not $py) {
        Warn "Python not found. Installing Python 3.12 with winget..."
        winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
        $py = "py -3"
    }
    Write-Host "Using: $py"

    Say "Creating Python environment (.venv)"
    Set-Location $AppDir
    Invoke-Expression "$py -m venv .venv"
    & "$AppDir\.venv\Scripts\python.exe" -m pip install --upgrade pip | Out-Null
    & "$AppDir\.venv\Scripts\python.exe" -m pip install -r requirements.txt
}

# ---------- Decoder programs ----------
function Get-ReleaseZip($repo, $patterns, $folder) {
    $dest = Join-Path $BinDir $folder
    if (Test-Path $dest) { Write-Host "  $folder already present - skipping"; return }
    try {
        $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ "User-Agent" = "RadioDeck" }
    } catch { Warn "Could not reach GitHub for $repo : $_"; return }
    $asset = $null
    foreach ($p in $patterns) {
        $asset = $rel.assets | Where-Object { $_.name -match $p -and $_.name -match '\.zip$' } | Select-Object -First 1
        if ($asset) { break }
    }
    if (-not $asset) {
        Warn "No Windows zip found in the latest $repo release ($($rel.tag_name)). Install it manually - see the Tools page."
        return
    }
    $zip = Join-Path $env:TEMP $asset.name
    Write-Host "  Downloading $($asset.name) from $repo $($rel.tag_name)"
    Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
    Expand-Archive $zip -DestinationPath $dest -Force
    Remove-Item $zip
}

if (-not $SkipTools) {
    Say "Downloading decoder programs into $BinDir"
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
    Get-ReleaseZip "rtlsdrblog/rtl-sdr-blog"   @('x64', 'win', 'Release') "rtl-sdr"
    Get-ReleaseZip "merbanan/rtl_433"          @('^rtl_433-win-x64', 'win-x64', 'w64') "rtl_433"
    Get-ReleaseZip "jvde-github/AIS-catcher"   @('x64', 'win') "ais-catcher"
    Get-ReleaseZip "bemasher/rtlamr"           @('windows.*amd64', 'windows') "rtlamr"
    Get-ReleaseZip "EliasOenal/multimon-ng"    @('win64', 'x64', 'win') "multimon-ng"

    # rtl-sdr zip has 32- and 64-bit folders; remove the 32-bit one so the right exe is found.
    Get-ChildItem (Join-Path $BinDir "rtl-sdr") -Directory -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^(x86|32|win32)$' } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

# ---------- Shortcut ----------
if (-not $NoShortcut -and -not $ToolsOnly) {
    Say "Creating desktop shortcut"
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "RadioDeck.lnk"))
    $lnk.TargetPath = Join-Path $AppDir "start.bat"
    $lnk.WorkingDirectory = $AppDir
    $ico = Join-Path $AppDir "packaging\icons\radiodeck.ico"
    if (Test-Path $ico) { $lnk.IconLocation = $ico }
    $lnk.Save()
}

Say "Checking tools"
if ($ToolsOnly) {
    foreach ($n in @("rtl_fm", "rtl_test", "rtl_tcp", "multimon-ng", "rtl_433-rtlsdr", "rtl_433", "AIS-catcher", "rtlamr")) {
        $f = Get-ChildItem $BinDir -Recurse -Filter "$n.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($f) { Write-Host ("  OK   " + $n.PadRight(15) + $f.FullName) } else { Write-Host ("  --   " + $n) }
    }
} else {
& "$AppDir\.venv\Scripts\python.exe" -c @"
from radiodeck import tools
for t in tools.status():
    print(('  OK   ' if t['found'] else '  --   ') + t['tool'].ljust(12) + (t['path'] or t['install']))
"@
}

Say "Done!"
Write-Host "IMPORTANT: the SDR must use the WinUSB driver. If rtl_test can't open it, run Zadig"
Write-Host "(https://zadig.akeo.ie), choose 'Bulk-In, Interface (Interface 0)' and install WinUSB."
Write-Host "Start RadioDeck from the desktop or Start menu shortcut."
