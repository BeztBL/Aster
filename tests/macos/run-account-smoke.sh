#!/bin/zsh
# No account data or running Codex application is used by this test.
set -euo pipefail
umask 077
root="${0:A:h:h:h}"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/aster-smoke.XXXXXXXX")"
scratch="${scratch:A}"  # Resolve /var → /private/var, matching Foundation’s currentDirectoryPath.
trap 'rm -rf -- "$scratch"' EXIT
compiler="${SWIFTC:-$root/scripts/macos/aster-swift.sh}"
flags=(-target "$(uname -m)-apple-macosx14.0" -parse-as-library -module-cache-path "$scratch/clang-cache")
"$compiler" "${flags[@]}" -module-name SwitcherCore -emit-library -static -emit-module \
  -emit-module-path "$scratch/SwitcherCore.swiftmodule" "$root"/Sources/Accounts/SwitcherCore/*.swift \
  -o "$scratch/libSwitcherCore.a"
"$compiler" "${flags[@]}" -I "$scratch" -L "$scratch" -lSwitcherCore \
  "$root/tests/macos/AccountLifecycle.swift" -o "$scratch/lifecycle"
cd "$scratch"
for step in migrate relaunch; do
  env -i PATH=/usr/bin:/bin HOME="$scratch" CFFIXED_USER_HOME="$scratch" \
    TMPDIR="$scratch" CODEX_HOME="$scratch/active" "$scratch/lifecycle" "$step"
done
