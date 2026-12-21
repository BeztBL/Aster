#!/bin/zsh
set -euo pipefail

REPO_DIR="${0:A:h}"
APP_NAME="AIUsageHub"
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

codesign --force --deep --sign - "${APP_DIR}"
echo "Built universal app: ${APP_DIR}"
