#!/bin/zsh
# This local test uses the prebuilt core from zsh build.sh --aster.
set -euo pipefail
umask 077
repo="${0:A:h:h:h}"
cd "$repo"
build="$repo/dist/aster-objects"
out="${1:-$repo/dist/aster-ui-test}"
mkdir -p "$out"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/aster-windows.XXXXXXXX")"
scratch="${scratch:A}"
trap 'rm -rf -- "$scratch"' EXIT
store="$(mktemp -d "$scratch/aster-preview.XXXXXXXX")"
app="$scratch/Preview.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources/assets"
cp assets/{orbit,alpine}.jpg "$app/Resources/assets/"
cat > "$app/Info.plist" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.aster.AccountWindowsTest</string>
<key>CFBundleExecutable</key><string>Preview</string>
<key>LSUIElement</key><true/>
</dict></plist>
XML
scripts/macos/aster-swift.sh -target "$(uname -m)-apple-macosx14.0" -parse-as-library \
  -module-cache-path "$build/clang-cache" -module-name AsterNative -I "$build" -L "$build" -lSwitcherCore \
  Sources/Accounts/Native/*.swift tests/macos/Account{Fixture,Windows}.swift -o "$app/MacOS/Preview"
env -i PATH=/usr/bin:/bin HOME="$scratch" CFFIXED_USER_HOME="$scratch" TMPDIR="$scratch" CODEX_HOME="$store/active" \
  "$app/MacOS/Preview" "$store" "$out"
