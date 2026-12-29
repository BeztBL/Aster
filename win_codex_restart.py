"""Restart the installed Windows Codex desktop app around a confirmed change."""
import ctypes as ct
from ctypes import wintypes as wt
from contextlib import contextmanager
import os
from pathlib import Path
import time

from desktop_accounts import AccountError


# The Start menu name is ChatGPT. A packaged desktop app and the standalone
# CLI can both be called Codex.exe, so names alone are never sufficient.
APP_ID = "OpenAI.Codex_2p2nqsd0c76g0!App"
if os.name == "nt":
    _kernel = ct.WinDLL("kernel32", use_last_error=True)
    _rm = ct.WinDLL("rstrtmgr", use_last_error=True)


def available(home):
    """A custom CLI home need not belong to the installed desktop app."""
    if os.name != "nt" or os.environ.get("AI_USAGE_HUB_MANUAL_RESTART") == "1":
        return False
    try:
        if home.resolve() != (Path.home() / ".codex").resolve():
            return False
        import pythoncom
        import win32api, win32gui, win32process, win32ts
        from win32com.shell import shell
        pythoncom.CoInitialize()
        try:
            shell.SHParseDisplayName("shell:AppsFolder\\" + APP_ID, 0)
            return True
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return False  # Missing package, optional dependency or desktop shell.



class _Process(ct.Structure):
    _fields_ = [("pid", wt.DWORD), ("created", wt.FILETIME)]


class _Info(ct.Structure):
    _fields_ = [("process", _Process), ("name", wt.WCHAR * 256),
                ("service", wt.WCHAR * 64), ("kind", wt.DWORD),
                ("status", wt.DWORD), ("session", wt.DWORD), ("restartable", wt.BOOL)]


def _identity(handle, pid):
    buf = ct.create_unicode_buffer(256)
    size = wt.UINT(len(buf))
    code = _kernel.GetApplicationUserModelId(handle, ct.byref(size), buf)
    if code == 15703:  # APPMODEL_ERROR_NO_APPLICATION
        return None
    if code:
        raise ct.WinError(code)
    if buf.value != APP_ID:
        return None
    return _process(handle, pid)


def _process(handle, pid):
    process = _Process(pid)
    unused = (wt.FILETIME * 3)()
    if not _kernel.GetProcessTimes(handle, ct.byref(process.created),
                                   *(ct.byref(t) for t in unused)):
        raise ct.WinError(ct.get_last_error())
    return process


def _windows():
    """Find only desktop window owners, even if the app is in the tray."""
    import win32api
    import win32gui
    import win32process
    import win32ts

    session = win32ts.ProcessIdToSessionId(os.getpid())
    candidates = {pid for sid, pid, name, _ in win32ts.WTSEnumerateProcesses(
        win32ts.WTS_CURRENT_SERVER_HANDLE)
        if sid == session and name.lower() in ("chatgpt.exe", "codex.exe")}
    owners = {}

    def collect(hwnd, _):
        try:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if pid not in candidates:
                return
            cls = win32gui.GetClassName(hwnd)
            if cls == "Chrome_WidgetWin_1" or cls.endswith("Electron_NotifyIconHostWindow"):
                owners[pid] = owners.get(pid, False) or (
                    cls == "Chrome_WidgetWin_1" and bool(win32gui.IsWindowVisible(hwnd)))
        except win32gui.error:
            pass  # The window was destroyed while enumerating.

    win32gui.EnumWindows(collect, None)
    result = []
    for pid, visible in owners.items():
        h = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            proc = _identity(wt.HANDLE(int(h)), pid)
            if proc is not None:
                result.append((proc, visible))
        finally:
            h.Close()
    return result


def _check(code):
    if code:
        raise ct.WinError(code)


@contextmanager
def _registered(process):
    """Register just one verified PID and creation time, never a file or tree."""
    session = wt.DWORD()
    key = ct.create_unicode_buffer(33)
    _check(_rm.RmStartSession(ct.byref(session), 0, key))
    try:
        _check(_rm.RmRegisterResources(session, 0, None, 1, ct.byref(process), 0, None))
        count, needed, reason = wt.UINT(1), wt.UINT(), wt.DWORD()
        info = _Info()
        _check(_rm.RmGetList(session, ct.byref(needed), ct.byref(count),
                             ct.byref(info), ct.byref(reason)))
        if reason.value or count.value != 1 or bytes(info.process) != bytes(process) or info.kind not in (1, 2):
            raise AccountError("desktop_busy")
        yield session
    finally:
        _rm.RmEndSession(session)


def _quit(process):
    with _registered(process) as session:
        # No RmForceShutdown. A veto or timeout must not change the account.
        _check(_rm.RmShutdown(session, 0, None))
    deadline = time.monotonic() + 6
    while _windows():
        if time.monotonic() >= deadline:
            raise AccountError("desktop_busy")
        time.sleep(0.15)


def _launch(item):
    from win32com.shell import shell, shellcon
    shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_INVOKEIDLIST | shellcon.SEE_MASK_FLAG_NO_UI,
                         lpIDList=item, nShow=1)


def _open(item):
    try:
        _launch(item)
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            if any(visible for _, visible in _windows()):
                return True
            time.sleep(0.25)
    except Exception:
        pass
    return False


def _apply(commit, item):
    try:
        windows = _windows()
        if len(windows) > 1:
            raise AccountError("desktop_busy")
        if windows:
            _quit(windows[0][0])
    except Exception:
        raise AccountError("desktop_busy") from None
    try:
        result = commit()
    except Exception:
        # The original transaction checks for intervening writes and rolls back.
        # Restore the window only if it was open before this failed change.
        if windows and not _open(item):
            raise AccountError("desktop_recovery") from None
        raise
    opened = _open(item)
    result["desktopStatus"] = ("restarted" if windows else "started") if opened else "unconfirmed"
    return result


def apply_with_restart(commit):
    # Called under AccountService.lock after the normal single-use confirmation.
    # No command, path, PID or app identifier is accepted from the browser.
    try:
        import pythoncom
        from win32com.shell import shell
        pythoncom.CoInitialize()
    except Exception:
        raise AccountError("desktop_unavailable") from None
    try:
        try:
            item, _ = shell.SHParseDisplayName("shell:AppsFolder\\" + APP_ID, 0)
        except Exception:
            raise AccountError("desktop_unavailable") from None
        return _apply(commit, item)
    finally:
        pythoncom.CoUninitialize()
