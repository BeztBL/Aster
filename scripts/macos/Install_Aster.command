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

domain="gui/$UID"
service="$domain/$identifier"
agent="$HOME/Library/LaunchAgents/$identifier.plist"
executable="$destination/Contents/MacOS/Aster"

# Aster and AI Usage Hub share a label. Only reload Aster's own active
# registration. Leave disabled, unloaded and customized agents alone.
owns_loaded_agent() {
  local job disabled
  [[ -d "$destination" && -f "$agent" && ! -L "$agent" ]] || return 1
  job="$(launchctl print "$service" 2>/dev/null)" || return 1
  disabled="$(launchctl print-disabled "$domain" 2>/dev/null)" || return 1
  [[ "$disabled" != *"\"$identifier\" => disabled"* ]] || return 1
  grep -Fxq $'\tpath = '"$agent" <<< "$job" || return 1
  grep -Fxq $'\tprogram = '"$executable" <<< "$job" || return 1
  ! plutil -extract Program raw "$agent" &>/dev/null || return 1
  [[ "$(plutil -extract Label raw "$agent")" == "$identifier" &&
     "$(plutil -extract ProgramArguments raw -expect array "$agent")" == 1 &&
     "$(plutil -extract ProgramArguments.0 raw "$agent")" == "$executable" &&
     "$(plutil -extract RunAtLoad raw -expect bool "$agent")" == true &&
     "$(plutil -extract KeepAlive raw -expect bool "$agent")" == false ]]
}

# A successful launch request can still be followed by an immediate exit.
wait_for_aster() {
  local pid pattern='^/Applications/Aster[.]app/Contents/MacOS/Aster( |$)'
  for attempt in {1..40}; do
    if pid="$(pgrep -u "$UID" -f "$pattern")"; then
      sleep 2
      [[ "$(pgrep -u "$UID" -f "$pattern")" == "$pid" ]] && return 0
    fi
    sleep 0.25
  done
  return 1
}

# Retain the old bundle until the replacement has actually started.
stage="$(mktemp -d "/Applications/.aster-install.XXXXXXXX")"
unloaded=0
reloaded=0
complete=0
cleanup() {
  if (( ! complete )); then
    if (( reloaded )); then
      launchctl bootout "$service" || print -u2 -- "Could not unload the new login item."
    fi
    if [[ -d "$stage/previous.app" ]]; then
      if [[ -d "$destination" && ! -e "$stage/Aster.app" ]]; then
        mv "$destination" "$stage/failed.app" || print -u2 -- "Could not move the new app."
      fi
      if [[ ! -e "$destination" ]] && mv "$stage/previous.app" "$destination"; then
        print -u2 -- "Restored the previous Aster. 已恢复原版本。"
      else
        print -u2 -- "Your previous app is in $stage/previous.app"
        return 1
      fi
    fi
    if (( unloaded )); then
      launchctl bootstrap "$domain" "$agent" || print -u2 -- "Could not reload the login item. Log out and back in."
    fi
  fi
  rm -rf -- "$stage"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
ditto "$source_app" "$stage/Aster.app" || fail "Could not stage Aster."
codesign --verify --deep --strict --all-architectures "$stage/Aster.app" || fail "Aster signature verification failed."
if owns_loaded_agent; then
  # launchd may otherwise retain the old ad hoc signature after replacement.
  launchctl bootout "$service" || fail "Could not unload Aster's login item. The app is unchanged."
  unloaded=1
fi
if [[ -d "$destination" ]]; then
  mv "$destination" "$stage/previous.app" || fail "Could not move the old Aster."
fi
mv "$stage/Aster.app" "$destination" || fail "Could not install Aster."
if (( unloaded )); then
  # RunAtLoad starts the replacement. Do not race it with a second launch.
  launchctl bootstrap "$domain" "$agent" || fail "Could not reload Aster's login item."
  reloaded=1
else
  open "$destination" --args --present || fail "macOS could not open Aster."
fi
wait_for_aster || fail "Aster did not stay open. Check the download and macOS security settings."
complete=1
if (( reloaded )); then
  # A launchd-started app can be running before Launch Services recognizes
  # it. Opening the bundle again here can create a second menu bar process.
  print -- "Aster is running. Click its menu bar icon to open the dashboard."
fi
print -- "Installed Aster to $destination"
