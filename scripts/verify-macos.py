"""Check the two Mac archives against this checkout without executing them."""
import plistlib
import stat
import struct
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def check_universal(data):
    # The release build uses lipo's standard 32-bit fat header and 64-bit slices.
    magic, count = struct.unpack_from(">II", data)
    check((magic, count) == (0xCAFEBABE, 2), "Expected a Universal Mach-O executable")
    arches = set()
    for index in range(count):
        cpu, _, offset, size, _ = struct.unpack_from(">IIIII", data, 8 + 20 * index)
        check(size >= 32 and offset + size <= len(data), "Invalid Mach-O slice bounds")
        header = struct.unpack_from("<IIII", data, offset)
        check(header[0] == 0xFEEDFACF and header[1] == cpu and header[3] == 2,
              "Invalid Mach-O executable slice")
        arches.add(cpu)
    check(arches == {0x01000007, 0x0100000C}, "Expected x86_64 and arm64")


def verify(archive, app):
    base = f"{app}.app/Contents/"
    binary = base + "MacOS/" + app
    installer = f"Install_{app}.command"
    info = plistlib.loads((ROOT / "Info.plist").read_bytes())
    resources = {name: name for name in (
        "compat.py", "discovery.py", "gemini_usage.py", "codex_attribution.py", "engine.py",
        "dashboard.html", "explorer.html", "preferences.js", "cosmos.css", "pricing.default.json",
        "assets/alpine.jpg", "assets/orbit.jpg", "assets/frost.png",
    )}
    resources.update({"app.png": "assets/app.png", "AIUsageHub.icns": "assets/AIUsageHub.icns"})
    if app == "Aster":
        info.update(CFBundleName=app, CFBundleDisplayName=app, CFBundleExecutable=app,
                    LSMinimumSystemVersion="14.0")
        resources.update({"accounts.js": "accounts.js", "updates.js": "updates.js",
                          "release_updates.py": "release_updates.py",
                          "AccountSwitcher-LICENSE.txt": "Sources/Accounts/LICENSE.txt"})
    files = {base + "Resources/" + name: path for name, path in resources.items()}
    files.update({name: name for name in ("LICENSE", "README.md", "SECURITY.md")})
    files[installer] = "scripts/macos/" + installer
    expected = set(files) | {binary, base + "Info.plist", base + "_CodeSignature/CodeResources"}
    with zipfile.ZipFile(archive) as z:
        members = z.infolist()
        check(len(set(z.namelist())) == len(members), "Duplicate ZIP entries")
        check({m.filename for m in members if not m.is_dir()} == expected,
              f"Unexpected or missing files in {archive}")
        for entry in members:
            mode = entry.external_attr >> 16
            if entry.is_dir():
                check(stat.S_ISDIR(mode) and any(f.startswith(entry.filename) for f in expected),
                      f"Unexpected folder {entry.filename}")
            else:
                check(stat.S_ISREG(mode), f"Non-regular file {entry.filename}")
        for name in (binary, installer, base + "Resources/engine.py"):
            check(z.getinfo(name).external_attr >> 16 & 0o111, f"Missing execute bit on {name}")
        check(plistlib.loads(z.read(base + "Info.plist")) == info, "Bundle version or metadata mismatch")
        check(plistlib.loads(z.read(base + "_CodeSignature/CodeResources")).get("files2"),
              "Missing signed resource manifest")
        for name, source in files.items():
            check(z.read(name) == (ROOT / source).read_bytes(), f"Source mismatch for {name}")
        check_universal(z.read(binary))
    print(f"Verified {archive.name} ({info['CFBundleShortVersionString']})")


if __name__ == "__main__":
    for name in ("Aster", "AIUsageHub"):
        verify(Path(sys.argv[1]) / f"{name}-macOS-Universal.zip", name)
