"""Zero-dependency Windows System Tray icon using standard library ctypes (Win32 Shell_NotifyIconW)."""

import os
from pathlib import Path
import threading
import time

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
SM_CXSMICON = 49
SM_CYSMICON = 50
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800

CMD_OPEN = 1001
CMD_REPORT = 1002
CMD_QUIT = 1003
CMD_WIDGET = 1004
WM_TIMER = 0x0113
NIF_INFO = 0x10
NIN_BALLOONUSERCLICK = WM_USER + 5


def start_windows_tray(on_open, on_report, on_quit, tooltip="Aster - AI Usage Hub", *, panel=None, get_update=None):
    """Start a background Win32 system tray icon thread on Windows. No-op on non-Windows."""
    if os.name != "nt":
        return None
    thread = threading.Thread(
        target=_run_win32_tray,
        args=(on_open, on_report, on_quit, tooltip, panel, get_update),
        name="ai-usage-hub-tray",
        daemon=True,
    )
    thread.start()
    return thread


def _tray_open_clicks(double_click_ms):
    # Explorer can emit UP, DBLCLK and UP for the same gesture. Open on the
    # first release without delaying single clicks or debouncing menu commands.
    last = None

    def accept(message):
        nonlocal last
        if message not in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
            return False
        now = time.monotonic()
        if last is not None and (now - last) * 1000 <= double_click_ms:
            return False
        last = now
        return True

    return accept


def _run_win32_tray(on_open, on_report, on_quit, tooltip, panel=None, get_update=None):
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    # Without explicit signatures ctypes truncates HWND, HMENU and HICON to 32 bits.
    def signature(func, result, *args):
        func.restype = result
        func.argtypes = args

    signature(kernel32.GetModuleHandleW, wintypes.HMODULE, wintypes.LPCWSTR)
    signature(user32.RegisterClassW, wintypes.ATOM, ctypes.POINTER(WNDCLASSW))
    signature(user32.CreateWindowExW, wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
              wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
              wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
    signature(user32.DefWindowProcW, LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    signature(user32.DestroyWindow, wintypes.BOOL, wintypes.HWND)
    signature(user32.SetForegroundWindow, wintypes.BOOL, wintypes.HWND)
    signature(user32.CreatePopupMenu, wintypes.HMENU)
    signature(user32.AppendMenuW, wintypes.BOOL, wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR)
    signature(user32.TrackPopupMenu, wintypes.BOOL, wintypes.HMENU, wintypes.UINT, ctypes.c_int,
              ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPRECT)
    signature(user32.DestroyMenu, wintypes.BOOL, wintypes.HMENU)
    signature(user32.LoadImageW, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
              ctypes.c_int, ctypes.c_int, wintypes.UINT)
    signature(user32.LoadIconW, wintypes.HICON, wintypes.HINSTANCE, ctypes.c_void_p)
    signature(user32.DestroyIcon, wintypes.BOOL, wintypes.HICON)
    signature(shell32.Shell_NotifyIconW, wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))

    def show_menu(hwnd):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "Aster · 打开面板 / Open")
        if panel:
            user32.AppendMenuW(menu, 8 if panel.enabled else MF_STRING, CMD_WIDGET, "桌面悬浮窗 / Floating window")
        user32.AppendMenuW(menu, MF_STRING, CMD_REPORT, "全量账本 / Full Ledger")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "退出 / Quit")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        user32.TrackPopupMenu(menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None)
        user32.DestroyMenu(menu)

    open_click = _tray_open_clicks(user32.GetDoubleClickTime())

    notified = None

    def balloon(title, message):
        notice = NOTIFYICONDATAW(ctypes.sizeof(NOTIFYICONDATAW), hwnd, 1, NIF_INFO)
        notice.szInfoTitle, notice.szInfo = title[:63], message[:255]
        notice.dwInfoFlags = 1  # NIIF_INFO
        return shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(notice))

    def toggle_widget():
        try:
            panel.set_enabled(not panel.enabled)
        except OSError:
            balloon("Aster", "悬浮窗启动失败，请检查 Python 的 Tcl/Tk 组件。 / Check Python Tcl/Tk.")

    def wnd_proc(hwnd, msg, wparam, lparam):
        nonlocal notified
        if msg == WM_TIMER and get_update:
            info = get_update() or {}
            version = info.get("version")
            if (version and version != notified and info.get("enabled") and info.get("available")
                    and not info.get("dismissed")):
                if balloon("Aster " + version, "有新版本，点击查看更新日志。 / Click to see what's new."):
                    notified = version
            return 0
        if msg == WM_TRAYICON:
            if open_click(lparam) or lparam == NIN_BALLOONUSERCLICK:
                threading.Thread(target=on_open, daemon=True).start()
            elif lparam == WM_RBUTTONUP:
                show_menu(hwnd)
            return 0
        if msg == WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == CMD_OPEN:
                threading.Thread(target=on_open, daemon=True).start()
            elif cmd == CMD_WIDGET and panel:
                threading.Thread(target=toggle_widget, daemon=True).start()
            elif cmd == CMD_REPORT:
                threading.Thread(target=on_report, daemon=True).start()
            elif cmd == CMD_QUIT:
                user32.DestroyWindow(hwnd)
                threading.Thread(target=on_quit, daemon=True).start()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc_ref = WNDPROC(wnd_proc)
    hinst = kernel32.GetModuleHandleW(None)
    cls_name = "AIUsageHubTrayWindow"
    wc = WNDCLASSW(0, proc_ref, 0, 0, hinst, None, None, None, None, cls_name)
    user32.RegisterClassW(ctypes.byref(wc))
    hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, None, None, hinst, None)
    if not hwnd:
        return
    icon = Path(__file__).resolve().parent / "assets" / "app.ico"
    custom_icon = user32.LoadImageW(None, str(icon), IMAGE_ICON,
                                   user32.GetSystemMetrics(SM_CXSMICON),
                                   user32.GetSystemMetrics(SM_CYSMICON), LR_LOADFROMFILE)
    hicon = custom_icon or user32.LoadIconW(None, IDI_APPLICATION)
    nid = NOTIFYICONDATAW(ctypes.sizeof(NOTIFYICONDATAW), hwnd, 1, NIF_MESSAGE | NIF_ICON | NIF_TIP, WM_TRAYICON, hicon, tooltip[:127])
    shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
    if get_update:
        signature(user32.SetTimer, ctypes.c_size_t, wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p)
        user32.SetTimer(hwnd, 1, 30000, None)
    try:
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if custom_icon:
            user32.DestroyIcon(custom_icon)
