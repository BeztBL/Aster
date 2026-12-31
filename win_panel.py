"""Bridge the optional Windows widget to the existing local usage and quota services."""
import json
import locale
import threading
import time

from compat import atomic_write_text
from win_widget import Widget


def token_label(value):
    if type(value) not in (int, float) or value < 0:
        return "—"
    for scale, unit in ((10**12, "T"), (10**9, "B"), (10**6, "M"), (1000, "K")):
        if value >= scale:
            return f"{value / scale:.2f}".rstrip("0").rstrip(".") + unit
    return str(int(value))


def remaining(snapshot):
    # Never show an old balance as current, including after a switch or reset.
    for row in snapshot.get("accounts", []):
        if not row.get("active") or row.get("kind") != "account":
            continue
        if row.get("stale") or row.get("needsLogin") or row.get("failed"):
            return None
        if row.get("reset5") and row["reset5"] <= time.time():
            return None
        value = row.get("five")
        if type(value) in (float, int) and 0 <= value <= 100:
            return round(value)
    return None


class FloatingPanel:
    def __init__(self, folder, server, usage, preferences, on_open, work_area):
        self.path = folder / ".floating-window.json"
        self.server, self.usage, self.preferences = server, usage, preferences
        self.on_open, self.work_area = on_open, work_area
        self.lock = threading.Lock()
        self.widget = self.stopped = self.position = None
        self.last_read, self.tokens = None, "—"
        self.closed = False

    @property
    def enabled(self):
        return self.widget is not None

    def restore(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                return
            xy = saved.get("position")
            if (isinstance(xy, list) and len(xy) == 2
                    and all(type(n) is int and abs(n) < 1_000_000 for n in xy)):
                self.position = tuple(xy)
            if saved.get("enabled") is True:
                self.set_enabled(True)
        except (ValueError, OSError, RecursionError):
            pass  # The tray and the rest of the dashboard are independent of Tk.

    def _save(self, enabled):
        atomic_write_text(self.path, json.dumps({"enabled": enabled, "position": self.position}))

    def _move(self, x, y):
        with self.lock:
            if self.enabled:
                self.position = (x, y)
                self._save(True)

    def _hide(self):
        # A widget close is a preference change, not a request to quit Aster.
        try:
            self.set_enabled(False)
        except OSError:
            self.close_widget()

    def _launch(self, callback, *args):
        threading.Thread(target=callback, args=args, daemon=True).start()

    def set_enabled(self, enabled):
        with self.lock:
            if self.closed or self.enabled == enabled:
                return
            if not enabled:
                self._save(False)
                self._stop()
                return
            widget = Widget(on_open=lambda: self._launch(self.on_open),
                            on_hide=lambda: self._launch(self._hide),
                            on_move=lambda x, y: self._launch(self._move, x, y),
                            position=self.position, work_area=self.work_area)
            if not widget.start():
                widget.stop()
                raise OSError("Cannot show the floating window. Check Python Tcl/Tk support.")
            try:
                self._save(True)
            except OSError:
                widget.stop()
                raise
            self.widget, self.stopped = widget, threading.Event()
            self._launch(self._refresh, widget, self.stopped)

    def _stop(self):
        if self.widget:
            self.stopped.set()
            self.widget.stop()
            self.widget = None

    def close_widget(self):
        with self.lock:
            self._stop()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()  # Preserve enabled state for the next launch.

    def observe(self, payload):
        # Reuse a recent dashboard scan instead of parsing the same logs twice.
        today = payload.get("scopes", {}).get("all", {}).get("ranges", {}).get("today", {})
        self.tokens = token_label(today.get("totalTokens"))
        self.last_read = time.monotonic()

    def _refresh(self, widget, stopped):
        try:
            language = (locale.getlocale()[0] or "").lower()
        except (ValueError, locale.Error):
            language = ""
        default = "zh" if language.startswith(("zh", "chinese")) else "en"
        while not stopped.is_set() and not self.server.stopping.is_set():
            quota, wait = None, 10
            try:
                info = self.server.accounts.handle({"action": "pollQuota", "scope": "active"})
                quota = remaining(info)
                if any(row.get("active") and row.get("refreshing") for row in info["accounts"]):
                    wait = 3
            except Exception:
                pass  # Unavailable accounts should not hide today's token count.
            lang = self.preferences().get("lang") or default
            widget.update({"tokens": self.tokens, "quota": quota, "lang": lang})
            with self.server.engine_lock:
                if stopped.is_set() or self.server.stopping.is_set():
                    return
                if self.last_read is None or time.monotonic() - self.last_read >= 29:
                    try:
                        self.observe(self.usage())
                    except Exception:
                        self.observe({})
                    widget.update({"tokens": self.tokens, "quota": quota, "lang": lang})
            stopped.wait(wait)
