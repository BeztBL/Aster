"""Create and inspect Aster .lnk files using Unicode Windows Shell interfaces.

Run in an isolated Python process. WScript.Shell converts paths and arguments
through the local ANSI code page, including on systems with a Unicode profile.
"""
from contextlib import contextmanager
import ctypes as ct
import os
from pathlib import Path
import sys
import uuid


def guid(value):
    return ct.create_string_buffer(uuid.UUID(value).bytes_le, 16)


SHELL_LINK = guid("00021401-0000-0000-C000-000000000046")
ISHELL_LINK_W = guid("000214F9-0000-0000-C000-000000000046")
IPERSIST_FILE = guid("0000010b-0000-0000-C000-000000000046")
PTR, INT, TEXT = ct.c_void_p, ct.c_int, ct.c_wchar_p


def call(obj, slot, types=(), *args):
    # COM slots are fixed by the interface ABI in shobjidl_core.h / objidl.h.
    table = ct.cast(obj, ct.POINTER(ct.POINTER(PTR))).contents
    result = ct.c_ulong if slot == 2 else ct.HRESULT  # IUnknown::Release returns ULONG
    return ct.WINFUNCTYPE(result, PTR, *types)(table[slot])(obj, *args)


@contextmanager
def shell_link():
    ole = ct.OleDLL("ole32")
    link, file = PTR(), PTR()
    ole.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    try:
        ole.CoCreateInstance(SHELL_LINK, None, 1, ISHELL_LINK_W, ct.byref(link))
        call(link, 0, (PTR, PTR), IPERSIST_FILE, ct.byref(file))  # QueryInterface
        yield link, file
    finally:
        if file:
            call(file, 2)
        if link:
            call(link, 2)
        ct.WinDLL("ole32").CoUninitialize()


def write(path, exe, directory, args, label):
    with shell_link() as (link, file):
        call(link, 20, (TEXT,), exe)  # SetPath
        call(link, 11, (TEXT,), args)  # SetArguments
        call(link, 9, (TEXT,), str(directory))  # SetWorkingDirectory
        call(link, 7, (TEXT,), label)  # SetDescription
        icon = directory / "assets" / "app.ico"
        if icon.is_file():
            call(link, 17, (TEXT, INT), str(icon), 0)  # SetIconLocation
        call(file, 6, (TEXT, INT), str(path), 1)  # IPersistFile::Save


def read(path):
    with shell_link() as (link, file):
        call(file, 5, (TEXT, INT), str(path), 0)  # IPersistFile::Load, STGM_READ
        buf = ct.create_unicode_buffer(32768)

        def string(slot):
            call(link, slot, (TEXT, INT), buf, len(buf))
            return buf.value

        # GetPath with SLGP_RAWPATH. Never resolve or run a shortcut.
        call(link, 3, (TEXT, INT, PTR, INT), buf, len(buf), None, 4)
        return buf.value, string(10), string(8), string(6)


def main(action, filename, *values):
    create = action in ("install", "create-startup")
    startup = action in ("create-startup", "matches-startup")
    if not create and action not in ("matches-startup", "matches-old"):
        return 1
    if len(values) != (2 if create else 1):
        return 1
    path = Path(filename)
    directory = Path(values[-1])
    if path.suffix.lower() != ".lnk" or path.is_symlink() or not directory.is_absolute():
        return 4
    script = directory / ("desktop_app.py" if startup else "windows_app.py")
    args = f'-B "{script}"' + (" --background" if startup else "")
    label = "Aster - Background startup" if startup else "Aster - AI usage and Codex accounts"
    if create:
        write(path, values[0], directory, args, label)
    if not path.is_file():
        return 4
    target, arguments, folder, description = read(path)
    if arguments.casefold() != args.casefold() or Path(folder) != directory:
        return 4
    if (create or startup) and description != label:
        return 4
    if create and Path(target) != Path(values[0]):
        return 5
    return 0


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit(1)
    try:
        sys.exit(main(*sys.argv[1:]))
    except OSError as error:
        print("Windows shortcut error", getattr(error, "winerror", None), file=sys.stderr)
        sys.exit(1)
