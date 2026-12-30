#!/usr/bin/env python3
"""Aster's Linux desktop entry point and optional Chromium app window."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def app_browser():
    """Use app mode only if the desktop already defaults to a supported browser."""
    if os.environ.get("BROWSER"):
        return None  # Keep explicit browser commands and user-supplied options.
    try:
        result = subprocess.run(["xdg-settings", "get", "default-web-browser"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=1, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    # Desktop IDs are not shell commands. Only launch known native executables.
    browsers = {
        b"google-chrome.desktop": ("google-chrome", "google-chrome-stable"),
        b"chromium.desktop": ("chromium", "chromium-browser"),
        b"chromium-browser.desktop": ("chromium-browser", "chromium"),
        b"chromium_chromium.desktop": ("chromium",),
        b"microsoft-edge.desktop": ("microsoft-edge", "microsoft-edge-stable"),
        b"brave-browser.desktop": ("brave-browser",),
    }
    for name in browsers.get(result.stdout.strip(), ()):
        path = shutil.which(name)
        if path and os.path.isabs(path):
            return path
    return None


def work_area():
    """GDK reports logical screen units under both Wayland and X11."""
    # Isolate optional GDK initialization from the background HTTP threads.
    # Without GDK the launcher still requests a compact default size.
    try:
        result = subprocess.run([sys.executable, "-B", __file__, "--work-area"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=1, check=True)
        x, y, width, height = map(int, result.stdout.split())
        if width > 24 and height > 24:
            return x, y, width, height
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def _print_work_area():
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk
    display = Gdk.Display.get_default() or Gdk.Display.open(None)
    if display:
        monitor = None
        if not os.environ.get("WAYLAND_DISPLAY"):
            # X11 exposes global pointer coordinates. Wayland owns placement.
            seat = display.get_default_seat()
            pointer = seat and seat.get_pointer()
            if pointer:
                _, x, y = pointer.get_position()
                monitor = display.get_monitor_at_point(x, y)
        monitor = monitor or display.get_primary_monitor() or display.get_monitor(0)
        if monitor:
            rect = monitor.get_workarea()
            print(rect.x, rect.y, rect.width, rect.height)


if __name__ == "__main__":
    if sys.argv[1:] == ["--work-area"]:
        _print_work_area()
    else:
        from desktop_app import main
        main()
