#!/usr/bin/env sh
set -eu

REPO_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
DATA_DIR="${AI_USAGE_HUB_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/AIUsageHub}"
STAGE_DIR="${DATA_DIR}/.stage-$$"
PY_BIN="${PYTHON:-$(command -v python3 || true)}"

if [ -z "$PY_BIN" ]; then
  echo "Error: python3 (3.9+) is required." >&2
  exit 1
fi
"$PY_BIN" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" || {
  echo "Error: Python 3.9 or newer is required." >&2
  exit 1
}

mkdir -p "$STAGE_DIR/assets"
chmod 700 "$DATA_DIR" "$STAGE_DIR"
for f in compat.py discovery.py gemini_usage.py codex_attribution.py engine.py win_tray.py desktop_app.py linux_app.py \
  desktop_accounts.py desktop_codex.py accounts.js desktop_accounts.js desktop_accounts.css \
  dashboard.html explorer.html desktop_bridge.js preferences.js cosmos.css pricing.default.json LICENSE \
  assets/app.png assets/orbit.jpg assets/alpine.jpg assets/frost.png; do
  cp "$REPO_DIR/$f" "$STAGE_DIR/$f"
done
cp "$REPO_DIR/assets/app.png" "$STAGE_DIR/app.png"

cat > "$STAGE_DIR/start" <<EOF
#!/usr/bin/env sh
exec "$PY_BIN" -B "$DATA_DIR/program/linux_app.py" "\$@"
EOF
chmod +x "$STAGE_DIR/start"

"$PY_BIN" -B "$STAGE_DIR/linux_app.py" --install-stage "$STAGE_DIR"
echo "Installed Aster to $DATA_DIR/program"
if [ "${1:-}" != "--no-launch" ]; then
  "$DATA_DIR/program/start"
fi
