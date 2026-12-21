# AI Usage Hub - Windows 10/11 One-Click Installer (PowerShell)
param([switch]$NoLaunch, [switch]$NoShortcuts)
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$DataDir  = if ($env:AI_USAGE_HUB_DATA_DIR) { $env:AI_USAGE_HUB_DATA_DIR } else { Join-Path $env:LOCALAPPDATA "AIUsageHub" }
$ProgDir  = Join-Path $DataDir "program"

function Find-Python39Plus {
    foreach ($cmd in @("py", "python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if (-not $found) { continue }
        $pyArgs = if ($cmd -eq "py") { @("-3", "-c") } else { @("-c") }
        try {
            $exe = & $found.Source @pyArgs "import sys; assert sys.version_info >= (3,9); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    return $null
}

$PyExe = Find-Python39Plus
if (-not $PyExe) {
    Write-Host "[ERROR] Python 3.9+ is required. Install via: winget install Python.Python.3.12" -ForegroundColor Red
    exit 1
}
$PyDir = Split-Path -Parent $PyExe
$PywExe = Join-Path $PyDir "pythonw.exe"
if (-not (Test-Path $PywExe)) { $PywExe = $PyExe }

$Files = @(
    "compat.py", "discovery.py", "gemini_usage.py", "codex_attribution.py", "engine.py",
    "win_tray.py", "desktop_app.py", "windows_app.py", "pricing.default.json", "LICENSE",
    "desktop_accounts.py", "desktop_codex.py", "accounts.js", "desktop_accounts.js", "desktop_accounts.css",
    "dashboard.html", "explorer.html", "desktop_bridge.js", "preferences.js", "cosmos.css",
    "assets\app.ico", "assets\app.png", "assets\orbit.jpg", "assets\alpine.jpg", "assets\frost.png"
)
foreach ($f in $Files) {
    if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot $f) -PathType Leaf)) {
        throw "Missing $f. Extract the entire Windows archive before installing."
    }
}
if (Test-Path -LiteralPath (Join-Path $ProgDir "desktop_app.py")) {
    & $PyExe -B (Join-Path $ProgDir "desktop_app.py") --stop
    if ($LASTEXITCODE -ne 0) { throw "Could not stop the previous version. Close AI Usage Hub and retry." }
}

New-Item -ItemType Directory -Force -Path (Join-Path $ProgDir "assets") | Out-Null
foreach ($f in $Files) {
    Copy-Item -Force -LiteralPath (Join-Path $RepoRoot $f) -Destination (Join-Path $ProgDir $f)
}

if (-not $NoShortcuts) {
    $Wsh = New-Object -ComObject WScript.Shell
    $Targets = @(
        (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Aster - AI Usage Hub.lnk"),
        (Join-Path ([Environment]::GetFolderPath("Desktop")) "Aster - AI Usage Hub.lnk")
    )
    foreach ($lnkPath in $Targets) {
        $sc = $Wsh.CreateShortcut($lnkPath)
        $sc.TargetPath = $PywExe
        $sc.Arguments = "-B `"$(Join-Path $ProgDir 'windows_app.py')`""
        $sc.WorkingDirectory = $ProgDir
        $sc.IconLocation = (Join-Path $ProgDir "assets\app.ico") + ",0"
        $sc.Description = "Aster - AI usage and Codex accounts"
        $sc.Save()
        $old = Join-Path (Split-Path -Parent $lnkPath) "AI Usage Hub.lnk"
        if ((Test-Path -LiteralPath $old) -and ($Wsh.CreateShortcut($old).Arguments -like '*windows_app.py*') -and
            ($Wsh.CreateShortcut($old).WorkingDirectory -eq $ProgDir)) {
            Remove-Item -LiteralPath $old -Force
        }
    }
}

Write-Host "Installed Aster to $ProgDir" -ForegroundColor Green
if (-not $NoLaunch) {
    & $PyExe -B (Join-Path $ProgDir "windows_app.py")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
