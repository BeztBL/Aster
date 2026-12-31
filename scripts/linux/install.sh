#!/usr/bin/env sh
set -eu
umask 077

REPO_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
DATA_DIR="${AI_USAGE_HUB_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/AIUsageHub}"
PY_BIN="${PYTHON:-$(command -v python3 || true)}"

if [ -z "$PY_BIN" ]; then
  echo "Error: python3 (3.9+) is required." >&2
  exit 1
fi
"$PY_BIN" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" || {
  echo "Error: Python 3.9 or newer is required." >&2
  exit 1
}

DATA_DIR="$("$PY_BIN" -c 'import os, sys; print(os.path.abspath(os.path.expanduser(sys.argv[1])))' "$DATA_DIR")"
mkdir -p "$DATA_DIR"
chmod 700 "$DATA_DIR"
STAGE_DIR="$(mktemp -d "$DATA_DIR/.stage.XXXXXXXX")"
trap 'rm -rf -- "$STAGE_DIR"' EXIT
mkdir "$STAGE_DIR/assets"
for f in compat.py discovery.py gemini_usage.py codex_attribution.py engine.py release_updates.py updates.js win_tray.py desktop_app.py linux_app.py \
  desktop_accounts.py desktop_codex.py accounts.js desktop_accounts.js desktop_accounts.css \
  dashboard.html explorer.html desktop_bridge.js preferences.js cosmos.css pricing.default.json LICENSE \
  assets/app.png assets/orbit.jpg assets/alpine.jpg assets/frost.png; do
  cp "$REPO_DIR/$f" "$STAGE_DIR/$f"
done
cp "$REPO_DIR/assets/app.png" "$STAGE_DIR/app.png"

# Desktop launchers and autostart don't inherit the installing terminal's
# environment. Keep the chosen data root and interpreter, even with spaces,
# apostrophes, or dollar signs in either path.
"$PY_BIN" - "$DATA_DIR" > "$STAGE_DIR/start" <<'PY'
import shlex, sys
from pathlib import Path
print("#!/usr/bin/env sh")
print("export AI_USAGE_HUB_DATA_DIR=" + shlex.quote(sys.argv[1]))
print("exec", shlex.join([sys.executable, "-B", str(Path(sys.argv[1]) / "program/linux_app.py")]), '"$@"')
PY
chmod 700 "$STAGE_DIR/start"

AI_USAGE_HUB_DATA_DIR="$DATA_DIR" "$PY_BIN" -B "$STAGE_DIR/linux_app.py" --install-stage "$STAGE_DIR"
echo "Installed Aster to $DATA_DIR/program"
if [ "${1:-}" != "--no-launch" ]; then
  "$DATA_DIR/program/start"
fi
