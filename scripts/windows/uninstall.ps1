param([switch]$RemoveData)
$ErrorActionPreference = "SilentlyContinue"

$DataDir = if ($env:AI_USAGE_HUB_DATA_DIR) { $env:AI_USAGE_HUB_DATA_DIR } else { Join-Path $env:LOCALAPPDATA "AIUsageHub" }
$ProgDir = Join-Path $DataDir "program"

if (Test-Path (Join-Path $ProgDir "desktop_app.py")) {
    python -B (Join-Path $ProgDir "desktop_app.py") --stop 2>$null
}
Remove-Item -Force (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\AI Usage Hub.lnk")
Remove-Item -Force (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Aster - AI Usage Hub.lnk")
$Startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$Script = Join-Path $ProgDir "desktop_app.py"
$Link = Join-Path $Startup "Aster - AI Usage Hub.lnk"
if ((Test-Path -LiteralPath $Link -PathType Leaf) -and !(Get-Item -LiteralPath $Link).LinkType) {
    $Entry = (New-Object -ComObject WScript.Shell).CreateShortcut($Link)
    if ($Entry.Description -eq 'Aster - Background startup' -and $Entry.Arguments -eq ('-B "' + $Script + '" --background')) {
        Remove-Item -Force -LiteralPath $Link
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
Remove-Item -Force (Join-Path ([Environment]::GetFolderPath("Desktop")) "AI Usage Hub.lnk")
Remove-Item -Force (Join-Path ([Environment]::GetFolderPath("Desktop")) "Aster - AI Usage Hub.lnk")
Remove-Item -Recurse -Force $ProgDir
if ($RemoveData) {
    Remove-Item -Recurse -Force $DataDir
}
Write-Host "Uninstalled Aster." -ForegroundColor Green
