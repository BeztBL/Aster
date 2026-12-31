#!/usr/bin/env bash
# Package only known public files, including when invoked in a used checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT
common=(compat.py discovery.py gemini_usage.py codex_attribution.py engine.py release_updates.py updates.js win_tray.py
        desktop_app.py desktop_accounts.py desktop_codex.py accounts.js desktop_accounts.js
        desktop_accounts.css dashboard.html explorer.html desktop_bridge.js preferences.js
        cosmos.css pricing.default.json README.md SECURITY.md LICENSE)
assets=(assets/app.png assets/orbit.jpg assets/alpine.jpg assets/frost.png)
export COPYFILE_DISABLE=1
for platform in Windows Linux; do
    target="$stage/Aster-$platform"
    mkdir -p "$target/assets"
    cp "${common[@]}" "$target/"
    cp "${assets[@]}" "$target/assets/"
done
win="$stage/Aster-Windows"
mkdir -p "$win/scripts/windows"
cp windows_app.py win_codex_restart.py win_panel.py win_widget.py win_shortcut.py Install_AIUsageHub_Windows.bat "$win/"
cp assets/app.ico "$win/assets/"
cp scripts/windows/{install,uninstall}.ps1 "$win/scripts/windows/"
linux="$stage/Aster-Linux"
mkdir -p "$linux/scripts/linux"
cp linux_app.py install.sh "$linux/"
cp scripts/linux/install.sh "$linux/scripts/linux/"
chmod +x "$linux/install.sh" "$linux/scripts/linux/install.sh"
cd "$stage"
zip -qr Aster-Windows.zip Aster-Windows
tar -czf Aster-Linux.tar.gz Aster-Linux
mv Aster-Linux.tar.gz Aster-Windows.zip "$root/"
