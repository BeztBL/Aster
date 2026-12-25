#!/bin/zsh
# Run from a clean checkout on macOS. Only ship the two signed app bundles
# and the installer and documentation for each one.
set -euo pipefail
cd "${0:A:h:h}"
zsh build.sh
zsh build.sh --aster --universal
zsh tests/macos/run-account-smoke.sh
zsh tests/macos/run-quota-smoke.sh
python3 tests/macos/installer_smoke.py

stage="$(mktemp -d "${TMPDIR:-/tmp}/aster-packages.XXXXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
for app in Aster AIUsageHub; do
  dest="$stage/$app"
  mkdir "$dest"
  cp -R "dist/$app.app" "$dest/"
  cp "scripts/macos/Install_$app.command" README.md LICENSE SECURITY.md "$dest/"
  chmod +x "$dest/Install_$app.command"
  codesign --verify --deep --strict --all-architectures "$dest/$app.app"
  lipo "$dest/$app.app/Contents/MacOS/$app" -verify_arch arm64 x86_64
  (cd "$dest" && zip -q -X -r "../$app-macOS-Universal.zip" .)
  mv "$stage/$app-macOS-Universal.zip" .
done
python3 scripts/verify-macos.py .
