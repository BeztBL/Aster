#!/bin/zsh
# Some Command Line Tools installations expose the same SwiftBridging module
# twice. Hide only the duplicate in the local compiler VFS, leaving the SDK alone.
set -eu
compiler="$(xcrun --find swiftc)"
export SDKROOT="${SDKROOT:-$(xcrun --sdk macosx --show-sdk-path)}"
headers="${compiler:h:h}/include/swift"
if [[ -f "$headers/module.modulemap" && -f "$headers/bridging.modulemap" ]] &&
    grep -q 'module SwiftBridging ' "$headers/module.modulemap" &&
    grep -q 'module SwiftBridging ' "$headers/bridging.modulemap"; then
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/aster-swift.XXXXXXXX")"
  trap 'rm -rf -- "$tmp"' EXIT
  : > "$tmp/empty.modulemap"
  python3 - "$headers/bridging.modulemap" "$tmp/empty.modulemap" > "$tmp/overlay.json" <<'PY'
import sys,json
print(json.dumps({"version":0,"roots":[{"name":sys.argv[1],"type":"file","external-contents":sys.argv[2]}]}))
PY
  "$compiler" -vfsoverlay "$tmp/overlay.json" "$@"
else
  exec "$compiler" "$@"
fi
