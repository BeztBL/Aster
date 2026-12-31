#!/bin/zsh
set -euo pipefail

REPO_DIR="${0:A:h}"
APP_NAME="AIUsageHub"
case "$*" in
  "") ;;
  --aster|"--aster --universal") APP_NAME="Aster" ;;
  *) echo "Usage: zsh build.sh [--aster [--universal]]" >&2; exit 2 ;;
esac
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

build_aster_slice() {
  local target="$1-apple-macosx14.0" build="$2"
  local compiler="$REPO_DIR/scripts/macos/aster-swift.sh"
  local -a flags
  mkdir -p "$build"
  flags=(-target "$target" -parse-as-library -module-cache-path "$build/clang-cache" -O -whole-module-optimization)
  "$compiler" "${flags[@]}" -module-name SwitcherCore -emit-library -static -emit-module \
    -emit-module-path "$build/SwitcherCore.swiftmodule" "$REPO_DIR"/Sources/Accounts/SwitcherCore/*.swift \
    -o "$build/libSwitcherCore.a"
  "$compiler" "${flags[@]}" -module-name AsterNative -I "$build" -emit-object \
    -emit-objc-header-path "$build/AsterNative-Swift.h" "$REPO_DIR"/Sources/Accounts/Native/*.swift \
    -o "$build/AsterNative.o"
  clang -target "$target" -O2 -fobjc-arc -DASTER_ACCOUNTS=1 -I "$build" -c "$REPO_DIR/Sources/main.m" -o "$build/main.o"
  "$compiler" -target "$target" "$build/main.o" "$build/AsterNative.o" -L "$build" -lSwitcherCore \
    -framework Cocoa -framework UniformTypeIdentifiers -framework WebKit -o "$build/Aster"
}

if [[ "$APP_NAME" == Aster ]]; then
  PLIST="$APP_DIR/Contents/Info.plist"
  for key in CFBundleName CFBundleDisplayName CFBundleExecutable; do
    plutil -replace "$key" -string Aster "$PLIST"
  done
  plutil -replace LSMinimumSystemVersion -string '14.0' "$PLIST"
  cp "$REPO_DIR/accounts.js" "$REPO_DIR/updates.js" "$REPO_DIR/release_updates.py" "$RES_DIR/"
  cp "$REPO_DIR/Sources/Accounts/LICENSE.txt" "$RES_DIR/AccountSwitcher-LICENSE.txt"
  # Keep host modules where tests/macos/run-account-ui.sh expects them.
  host_arch="$(uname -m)"
  build="$REPO_DIR/dist/aster-objects"
  build_aster_slice "$host_arch" "$build"
  if [[ "${2:-}" == "--universal" ]]; then
    other_arch=arm64
    if [[ "$host_arch" == arm64 ]]; then other_arch=x86_64; fi
    build_aster_slice "$other_arch" "$build-$other_arch"
    lipo -create "$build/Aster" "$build-$other_arch/Aster" -output "$MACOS_DIR/Aster"
    lipo "$MACOS_DIR/Aster" -verify_arch arm64 x86_64
  else
    plutil -insert AsterLocalBuild -bool YES "$PLIST"
    cp "$build/Aster" "$MACOS_DIR/Aster"
  fi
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
codesign --verify --deep --strict --all-architectures "${APP_DIR}"
echo "Built app: ${APP_DIR}"
