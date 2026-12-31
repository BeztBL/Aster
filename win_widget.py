"""Optional, always-on-top Aster meter for the Windows interactive desktop."""

import ctypes
import os
import threading

_WIDTH, _HEIGHT = 304, 64
_CLEAR = "#010203"


def _placement(area, point, screen):
    """Return physical geometry, keeping the whole meter on the selected display."""
    if area:
        left, top, width, height, dpi = area
    else:
        left, top, width, height, dpi = 0, 0, *screen, 96
    scale = min(dpi / 96, width / _WIDTH, height / _HEIGHT)
    w, h = round(_WIDTH * scale), round(_HEIGHT * scale)
    right, bottom = left + width - w, top + height - h
    margin = round(20 * scale)
    x, y = point if point is not None else (right - margin, bottom - margin)
    return (min(right, max(left, x)), min(bottom, max(top, y))), scale


def _values(snapshot):
    quota = snapshot.get("quota")
    if type(quota) is not int or not 0 <= quota <= 100:
        quota = None
    return str(snapshot.get("tokens", "—")), quota, snapshot.get("lang") == "en"


class Widget:
    """All Tk references stay on the UI thread, including during teardown."""

    def __init__(self, on_open, on_hide, on_move, position=None, work_area=None):
        self.on_open, self.on_hide, self.on_move = on_open, on_hide, on_move
        self.position, self.work_area = position, work_area
        self._values = _values({})
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        if os.name != "nt":
            return False
        with self._lock:
            if not self._thread or not self._thread.is_alive():
                self._closed, self._ready = threading.Event(), threading.Event()
                self._thread = threading.Thread(target=self._run, name="aster-widget", daemon=True)
                self._thread.start()
            ready, closed = self._ready, self._closed
        if not ready.wait(4):
            closed.set()
            return False
        return not closed.is_set()

    def update(self, snapshot):
        # Keep just the latest display values. No account objects or queued history.
        with self._lock:
            self._values = _values(snapshot)

    def stop(self):
        with self._lock:
            thread = self._thread
            if thread:
                self._closed.set()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=1)

    def _run(self):
        try:
            self._show()
        except (ImportError, OSError, RuntimeError):
            # Tcl/Tk is optional on Windows. The dashboard and tray still work.
            pass
        finally:
            self._closed.set()
            self._ready.set()

    def _show(self):
        import tkinter as tk
        try:
            # Never change the process-wide DPI policy of the tray or browser.
            dpi = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
            dpi.argtypes, dpi.restype = [ctypes.c_void_p], ctypes.c_void_p
            dpi(-3)  # PER_MONITOR_AWARE
        except (AttributeError, OSError):
            pass
        try:
            root = tk.Tk()
            try:
                root.withdraw()
                root.title("Aster Widget")
                root.overrideredirect(True)
                root.attributes("-toolwindow", True, "-topmost", True,
                                "-transparentcolor", _CLEAR, "-alpha", 0.96)
                canvas = tk.Canvas(root, bg=_CLEAR, highlightthickness=0, borderwidth=0, cursor="hand2")
                canvas.pack(fill="both", expand=True)
                window = _Window(self, root, canvas)
                window.restore(self.position)
                if self._closed.is_set():
                    return
                root.deiconify()
                root.update_idletasks()
                self._ready.set()
                root.after(150, window.tick)
                root.mainloop()
            finally:
                root.destroy()
        except tk.TclError:
            # No graphical session or a Python installation without Tcl resources.
            return


class _Window:
    def __init__(self, owner, root, canvas):
        self.owner, self.root, self.canvas = owner, root, canvas
        self.press = None
        self.values = None
        root.protocol("WM_DELETE_WINDOW", self.hide)
        canvas.bind("<ButtonPress-1>", self.down)
        canvas.bind("<B1-Motion>", self.motion)
        canvas.bind("<ButtonRelease-1>", self.up)
        canvas.bind("<Motion>", self.hover)
        canvas.bind("<Leave>", lambda _: canvas.itemconfigure("close", fill="#b7c9e6"))

    def restore(self, point):
        area = self.owner.work_area(point) if self.owner.work_area else None
        screen = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.position, self.scale = _placement(area, point, screen)
        self.move(*self.position)
        self.draw()

    def move(self, x, y):
        s = self.scale
        # Keep the leading + even for negative coordinates on secondary displays.
        self.root.geometry(f"{round(_WIDTH*s)}x{round(_HEIGHT*s)}+{x}+{y}")

    def tick(self):
        if self.owner._closed.is_set():
            self.root.quit()
            return
        if self.values != self.owner._values:
            self.draw()
        self.root.after(150, self.tick)

    def hide(self):
        self.owner._closed.set()
        self.root.quit()
        self.owner.on_hide()

    def hover(self, event):
        self.canvas.itemconfigure("close", fill="#ffffff" if event.x > 268*self.scale else "#b7c9e6")

    def down(self, event):
        self.press = event.x_root, event.y_root
        self.closing = event.x > 268*self.scale
        self.dragging = False

    def motion(self, event):
        if not self.press or self.closing:
            return
        dx, dy = event.x_root - self.press[0], event.y_root - self.press[1]
        if not self.dragging and max(abs(dx), abs(dy)) < 4*self.scale:
            return
        self.dragging = True
        self.canvas.configure(cursor="fleur")
        self.move(self.position[0] + dx, self.position[1] + dy)

    def up(self, event):
        if not self.press:
            return
        self.motion(event)
        x, y = self.press
        self.press = None
        if self.dragging:
            self.canvas.configure(cursor="hand2")
            self.restore((self.position[0] + event.x_root - x, self.position[1] + event.y_root - y))
            self.owner.position = self.position
            self.owner.on_move(*self.position)
        elif self.closing:
            if 268*self.scale < event.x < _WIDTH*self.scale and 0 <= event.y < _HEIGHT*self.scale:
                self.hide()
        else:
            self.owner.on_open()

    def draw(self):
        c, s = self.canvas, self.scale
        self.values = self.owner._values
        tokens, quota, en = self.values
        c.delete("all")

        def coords(*points):
            return [round(n*s) for n in points]

        def line(*points, color, width=1, **kw):
            c.create_line(*coords(*points), fill=color, width=max(1, round(width*s)), capstyle="round", **kw)

        def text(x, y, value, size, color, anchor="w", family="Segoe UI Semibold"):
            c.create_text(*coords(x, y), text=value, anchor=anchor, fill=color,
                          font=(family, -round(size*s)))

        # Layered rim and a cool upper reflection on a translucent navy surface.
        for inset, color in [(0, "#7494bf"), (1, "#293f62"), (2, "#172b49")]:
            a, b, d = inset, _WIDTH - inset - 1, _HEIGHT - inset - 1
            c.create_polygon(*coords(24, a, b-24, a, b, a, b, 24, b, d-24, b, d, b-24, d,
                                     24, d, a, d, a, d-24, a, 24, a, a),
                             smooth=True, splinesteps=24, fill=color)
        line(24, 1, 124, 1, color="#a1c4ed")
        for x in (13, 17):
            for y in (27, 32, 37):
                c.create_oval(*coords(x-1, y-1, x+1, y+1), fill="#849fc5", outline="")
        line(28, 44, 40, 19, 52, 44, color="#cce4ff", width=3)
        line(24, 43, 40, 37, 57, 25, color="#94bfff", width=2, smooth=True)
        c.create_polygon(*coords(53,14, 54,19, 59,20, 54,21, 53,26, 52,21, 47,20, 52,19),
                         fill="#e2eaff")
        label_font = "Segoe UI" if en else "Microsoft YaHei UI"
        text(66, 18, "Today · Tokens" if en else "今日 Token", 11, "#c3d5ef", family=label_font)
        text(65, 41, tokens, min(21, 144/max(1, len(tokens))), "#ffffff")
        line(161, 15, 161, 49, color="#435d80")
        text(177, 20, "5h left" if en else "5h 剩余", 11, "#c3d5ef", family=label_font)
        accent = "#adc1dc" if quota is None else "#ffbf8f" if quota <= 15 else "#77e3d3"
        text(259, 20, "—" if quota is None else f"{quota}%", 14, accent, "e")
        line(179, 42, 257, 42, color="#3b5274", width=5)
        if quota:
            line(179, 42, 179+78*quota/100, 42, color=accent, width=5)
        for y1, y2 in ((27, 37), (37, 27)):
            line(279, y1, 289, y2, color="#b7c9e6", width=1.5, tags="close")
