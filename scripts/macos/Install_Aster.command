#!/bin/zsh
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin

source_app="${0:A:h}/Aster.app"
destination="/Applications/Aster.app"
identifier=io.github.ai-usage-hub

fail() {
  print -u2 -- "$1"
  exit 1
}

check_app() {
  [[ -d "$1" && ! -L "$1" && -x "$1/Contents/MacOS/Aster" ]] &&
    [[ "$(plutil -extract CFBundleIdentifier raw "$1/Contents/Info.plist")" == "$identifier" ]]
}

version="$(sw_vers -productVersion)"
(( ${version%%.*} >= 14 )) || fail "Aster needs macOS 14 or later."
check_app "$source_app" || fail "Keep Install_Aster.command next to the extracted Aster.app."
[[ "${source_app:A}" != "$destination" ]] || fail "Aster is already in /Applications."
if [[ -e "$destination" || -L "$destination" ]]; then
  check_app "$destination" || fail "An unrelated Aster.app is already installed. It has been left untouched."
fi
if pgrep -f '/(Aster|AIUsageHub)\.app/Contents/MacOS/(Aster|AIUsageHub)( |$)' >/dev/null; then
  fail "Quit Aster and AI Usage Hub before installing. 请先退出 Aster 和 AI Usage Hub。"
fi

# Verify the staged copy before touching the installed app. Keep user data in place.
stage="$(mktemp -d /Applications/.aster-install.XXXXXXXX)"
trap 'if [[ ! -e "$stage/previous.app" ]]; then rm -rf -- "$stage"; fi' EXIT
ditto "$source_app" "$stage/Aster.app"
codesign --verify --deep --strict --all-architectures "$stage/Aster.app"
if [[ -d "$destination" ]]; then
  mv "$destination" "$stage/previous.app"
fi
if ! mv "$stage/Aster.app" "$destination"; then
  if [[ -d "$stage/previous.app" ]]; then
    mv "$stage/previous.app" "$destination" || fail "Your previous app is in $stage/previous.app"
  fi
  fail "Could not install Aster."
fi
if [[ -d "$stage/previous.app" ]]; then rm -rf -- "$stage/previous.app"; fi
print -- "Installed Aster to $destination"
open "$destination" --args --present
