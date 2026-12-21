#!/bin/zsh
# Uses the installed Codex CLI only as a config editor. No live credentials,
# provider requests, or Desktop actions are needed.
set -euo pipefail
umask 077
root="${0:A:h:h:h}"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/aster-custom-api.XXXXXXXX")"
scratch="${scratch:A}"
trap 'rm -rf -- "$scratch"' EXIT
compiler="$root/scripts/macos/aster-swift.sh"
flags=(-sdk "$(xcrun --sdk macosx --show-sdk-path)" -target "$(uname -m)-apple-macosx14.0" -parse-as-library -module-cache-path "$scratch/clang-cache")
"$compiler" "${flags[@]}" -module-name SwitcherCore -emit-library -static -emit-module \
  -emit-module-path "$scratch/SwitcherCore.swiftmodule" "$root"/Sources/Accounts/SwitcherCore/*.swift \
  -o "$scratch/libSwitcherCore.a"
"$compiler" "${flags[@]}" -I "$scratch" -L "$scratch" -lSwitcherCore \
  "$root/tests/macos/CustomAPISmoke.swift" -o "$scratch/smoke"
cd "$scratch"
env -i PATH=/usr/bin:/bin HOME="$scratch" CFFIXED_USER_HOME="$scratch" TMPDIR="$scratch" \
  CODEX_HOME="$scratch/active" /usr/bin/sandbox-exec -p '(version 1) (allow default) (deny network*)' \
  "$scratch/smoke"
