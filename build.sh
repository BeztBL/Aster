#!/bin/zsh
set -euo pipefail

REPO_DIR="${0:A:h}"
APP_NAME="AIUsageHub"
if [[ "${1:-}" == "--aster" ]]; then
  APP_NAME="Aster"
fi
APP_DIR="${REPO_DIR}/dist/${APP_NAME}.app"
MACOS_DIR="${APP_DIR}/Contents/MacOS"
RES_DIR="${APP_DIR}/Contents/Resources"

rm -rf "${APP_DIR}"
mkdir -p "${MACOS_DIR}" "${RES_DIR}"

cp "${REPO_DIR}/Info.plist" "${APP_DIR}/Contents/Info.plist"
cp "${REPO_DIR}/compat.py" "${RES_DIR}/compat.py"
cp "${REPO_DIR}/discovery.py" "${RES_DIR}/discovery.py"
cp "${REPO_DIR}/gemini_usage.py" "${RES_DIR}/gemini_usage.py"
cp "${REPO_DIR}/codex_attribution.py" "${RES_DIR}/codex_attribution.py"
cp "${REPO_DIR}/engine.py" "${RES_DIR}/engine.py"
cp "${REPO_DIR}/dashboard.html" "${RES_DIR}/dashboard.html"
cp "${REPO_DIR}/explorer.html" "${RES_DIR}/explorer.html"
cp "${REPO_DIR}/preferences.js" "${RES_DIR}/preferences.js"
cp "${REPO_DIR}/cosmos.css" "${RES_DIR}/cosmos.css"
mkdir -p "${RES_DIR}/assets"
cp "${REPO_DIR}/assets/"{orbit,alpine}.jpg "${REPO_DIR}/assets/"frost.png "${RES_DIR}/assets/"
cp "${REPO_DIR}/pricing.default.json" "${RES_DIR}/pricing.default.json"
cp "${REPO_DIR}/assets/app.png" "${RES_DIR}/app.png"
cp "${REPO_DIR}/assets/AIUsageHub.icns" "${RES_DIR}/AIUsageHub.icns"
chmod +x "${RES_DIR}/engine.py"

if [[ "$APP_NAME" == Aster ]]; then
  # Local macOS edition. Use the native architecture of this Mac.
  PLIST="$APP_DIR/Contents/Info.plist"
  for key in CFBundleName CFBundleDisplayName CFBundleExecutable; do
    plutil -replace "$key" -string Aster "$PLIST"
  done
  plutil -replace CFBundleShortVersionString -string '1.8.3' "$PLIST"
  plutil -replace CFBundleVersion -string '18' "$PLIST"
  plutil -replace LSMinimumSystemVersion -string '14.0' "$PLIST"
  plutil -insert AsterLocalBuild -bool YES "$PLIST"
  cp "$REPO_DIR/accounts.js" "$RES_DIR/"
  cp "$REPO_DIR/Sources/Accounts/LICENSE.txt" "$RES_DIR/AccountSwitcher-LICENSE.txt"
  build="$REPO_DIR/dist/aster-objects"
  mkdir -p "$build"
  target="$(uname -m)-apple-macosx14.0"
  compiler="$REPO_DIR/scripts/macos/aster-swift.sh"
  flags=(-target "$target" -parse-as-library -module-cache-path "$build/clang-cache" -O -whole-module-optimization)
  "$compiler" "${flags[@]}" -module-name SwitcherCore -emit-library -static -emit-module \
    -emit-module-path "$build/SwitcherCore.swiftmodule" "$REPO_DIR"/Sources/Accounts/SwitcherCore/*.swift \
    -o "$build/libSwitcherCore.a"
  "$compiler" "${flags[@]}" -module-name AsterNative -I "$build" -emit-object \
    -emit-objc-header-path "$build/AsterNative-Swift.h" "$REPO_DIR"/Sources/Accounts/Native/*.swift \
    -o "$build/AsterNative.o"
  clang -target "$target" -O2 -fobjc-arc -DASTER_ACCOUNTS=1 -I "$build" -c "$REPO_DIR/Sources/main.m" -o "$build/main.o"
  "$compiler" -target "$target" "$build/main.o" "$build/AsterNative.o" -L "$build" -lSwitcherCore \
    -framework Cocoa -framework UniformTypeIdentifiers -framework WebKit -o "$MACOS_DIR/$APP_NAME"
else
# Compile Universal macOS Binary (Apple Silicon arm64 + Intel x86_64)
clang \
  -O2 \
  -fobjc-arc \
  -arch arm64 \
  -arch x86_64 \
  -mmacosx-version-min=13.0 \
  -framework Cocoa \
  -framework WebKit \
  -framework UniformTypeIdentifiers \
  "${REPO_DIR}/Sources/main.m" \
  -o "${MACOS_DIR}/${APP_NAME}"

fi

codesign --force --deep --sign - "${APP_DIR}"
echo "Built app: ${APP_DIR}"
