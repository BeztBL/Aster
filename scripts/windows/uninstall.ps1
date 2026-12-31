param([switch]$RemoveData)
$ErrorActionPreference = "SilentlyContinue"

$DataDir = if ($env:AI_USAGE_HUB_DATA_DIR) { $env:AI_USAGE_HUB_DATA_DIR } else { Join-Path $env:LOCALAPPDATA "AIUsageHub" }
$ProgDir = Join-Path $DataDir "program"

$Script = Join-Path $ProgDir "desktop_app.py"
if (Test-Path -LiteralPath $Script -PathType Leaf) {
    python -B $Script --stop 2>$null
}

$Programs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$Startup = Join-Path $Programs "Startup"
$Shortcut = Join-Path $ProgDir "win_shortcut.py"
if (Test-Path -LiteralPath $Shortcut -PathType Leaf) {
    $Link = Join-Path $Startup "Aster - AI Usage Hub.lnk"
    if ((Test-Path -LiteralPath $Link -PathType Leaf) -and !(Get-Item -LiteralPath $Link).LinkType) {
        python -I -B $Shortcut matches-startup $Link $ProgDir
        if ($? -and $LASTEXITCODE -eq 0) { Remove-Item -Force -LiteralPath $Link }
    }
    foreach ($Folder in @($Programs, [Environment]::GetFolderPath("Desktop"))) {
        if (-not $Folder) { continue }
        foreach ($Name in @("AI Usage Hub.lnk", "Aster - AI Usage Hub.lnk")) {
            $Link = Join-Path $Folder $Name
            if ((Test-Path -LiteralPath $Link -PathType Leaf) -and !(Get-Item -LiteralPath $Link).LinkType) {
                python -I -B $Shortcut matches-old $Link $ProgDir
                if ($? -and $LASTEXITCODE -eq 0) { Remove-Item -Force -LiteralPath $Link }
            }
        }
    }
}
$Legacy = Join-Path $Startup "AIUsageHub.vbs"
if ((Test-Path -LiteralPath $Legacy -PathType Leaf) -and !(Get-Item -LiteralPath $Legacy).LinkType) {
    $Lines = @(Get-Content -LiteralPath $Legacy -Encoding UTF8 | Where-Object { $_ })
    if ($Lines.Count -eq 2 -and $Lines[0] -eq 'Set WshShell = CreateObject("WScript.Shell")' -and
        $Lines[1] -match ('^WshShell\.Run """[^"]+"" -B ""' + [regex]::Escape($Script) + '"" --background", 0, False$')) {
        Remove-Item -Force -LiteralPath $Legacy
    }
}
Remove-Item -Recurse -Force -LiteralPath $ProgDir
if ($RemoveData) {
    Remove-Item -Recurse -Force -LiteralPath $DataDir
}
Write-Host "Uninstalled Aster." -ForegroundColor Green
