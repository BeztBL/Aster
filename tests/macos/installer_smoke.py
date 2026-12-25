"""Run the shipped installer against temporary bundles and a simulated launchd."""
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest

INSTALLER = Path(__file__).resolve().parents[2] / "scripts/macos/Install_Aster.command"
LABEL = "io.github.ai-usage-hub"

# Use shell functions in a disposable copy. The shipped script always uses the
# system PATH and has no test-mode flags or environment overrides.
STUBS = r"""
sw_vers() { echo 14.0; }
sleep() { :; }
codesign() { [[ "$CASE" != invalid ]]; }
pgrep() {
  [[ "$CASE" == busy ]] && return 0
  [[ -e "$HOME/running" ]] || return 1
  echo 1234
  if [[ "$CASE" == crash ]]; then rm "$HOME/running"; fi
}
open() {
  echo open >> "$HOME/events"
  [[ "$CASE" != blocked ]] || return 1
  touch "$HOME/running"
}
launchctl() {
  case "$1" in
    print)
      [[ "$CASE" != unloaded ]] || return 1
      printf '\tpath = %s\n\tprogram = %s\n' "$agent" "$executable"
      ;;
    print-disabled)
      if [[ "$CASE" == disabled ]]; then echo '"io.github.ai-usage-hub" => disabled'; fi
      ;;
    bootout)
      echo bootout >> "$HOME/events"
      [[ "$CASE" != locked ]] || return 1
      rm -f "$HOME/running"
      ;;
    bootstrap)
      local build="$(cat "$destination/build")"
      print -- "bootstrap $build" >> "$HOME/events"
      [[ "$CASE" != rejected || "$build" == old ]] || return 1
      touch "$HOME/running"
      ;;
    *) exit 99 ;;
  esac
}
"""


class InstallerTests(unittest.TestCase):
    def exercise(self, case, events, expected="new", success=True):
        with tempfile.TemporaryDirectory(prefix="Aster test ") as tmp:
            home = Path(tmp)
            apps = home / "Applications"
            dest = apps / "Aster.app"
            apps.mkdir()
            for app, version in [(dest, "old"), (home / "Aster.app", "new")]:
                if case == "fresh" and app == dest:
                    continue
                binary = app / "Contents/MacOS/Aster"
                binary.parent.mkdir(parents=True)
                binary.touch(mode=0o755)
                (app / "build").write_text(version)
                (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": LABEL}))
            agent = home / "Library/LaunchAgents" / (LABEL + ".plist")
            args = [str(dest / "Contents/MacOS/Aster")]
            if case == "custom":
                args.append("--custom")
            if case == "legacy":
                args = [str(apps / "AIUsageHub.app/Contents/MacOS/AIUsageHub")]
            original = plistlib.dumps(dict(Label=LABEL, ProgramArguments=args, RunAtLoad=True, KeepAlive=False))
            if case not in ("fresh", "blocked"):
                agent.parent.mkdir(parents=True)
                agent.write_bytes(original)
            script = home / INSTALLER.name
            source = INSTALLER.read_text().replace("/Applications/", "$HOME/Applications/")
            self.assertIn('destination="$HOME/Applications/Aster.app"', source)
            self.assertIn('mktemp -d "$HOME/Applications/.aster-install.', source)
            script.write_text(STUBS + source)
            result = subprocess.run(["/bin/zsh", "-f", script], cwd=home,
                                    env={"HOME": tmp, "CASE": case}, timeout=15, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, success, (case, result.stdout, result.stderr))
            self.assertEqual((dest / "build").read_text(), expected, case)
            self.assertFalse(list(apps.glob(".aster-install.*")), case)
            log = home / "events"
            self.assertEqual(log.read_text().splitlines() if log.exists() else [], events, case)
            if case in ("fresh", "blocked"):
                self.assertFalse(agent.exists())
            else:
                self.assertEqual(agent.read_bytes(), original)

    def test_login_item(self):
        self.exercise("active", ["bootout", "bootstrap new", "open"])
        for case in ("fresh", "custom", "legacy", "unloaded", "disabled"):
            with self.subTest(case=case):
                self.exercise(case, ["open"])

    def test_preflight(self):
        self.exercise("invalid", [], "old", False)
        self.exercise("busy", [], "old", False)
        self.exercise("locked", ["bootout"], "old", False)

    def test_rollback(self):
        self.exercise("blocked", ["open"], "old", False)
        self.exercise("rejected", ["bootout", "bootstrap new", "bootstrap old"], "old", False)
        self.exercise("crash", ["bootout", "bootstrap new", "bootout", "bootstrap old"], "old", False)


if __name__ == "__main__":
    unittest.main()
