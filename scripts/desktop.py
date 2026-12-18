"""Entry point for the packaged desktop app.

The UI is served by the loopback API and rendered in a native window — WebView2 on
Windows, WKWebView on macOS — not the default browser. The window is the application:
closing it stops the server and the process. ``--no-browser`` runs the server alone for
headless use and automation.

The window is frameless: the page draws its own titlebar, and the buttons there call
:class:`_DesktopApi`. Windows loses the parts the system frame used to provide, so the
Win32 messages below put back taskbar-aware maximising, and the page drives the draggable
titlebar and the edge resizing through :class:`_DesktopApi`. macOS keeps its own window
manager and uses pywebview's move/maximise calls.
"""

from __future__ import annotations

import argparse
import ctypes
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

TITLE = "GridFinance"

_IS_WINDOWS = sys.platform == "win32"
_WM_NCCALCSIZE = 0x0083
_WM_GETMINMAXINFO = 0x0024
_WM_CLOSE = 0x0010
_GWL_STYLE = -16
_GWLP_WNDPROC = -4
_WS_THICKFRAME = 0x00040000
_WS_VISIBLE = 0x10000000
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_MIN_SIZE = (1024, 640)

if _IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _user32.FindWindowW.restype = wintypes.HWND
    _user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_uint]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.SendMessageW.restype = ctypes.c_ssize_t
    _user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                     wintypes.LPARAM]
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                     wintypes.LPARAM]
    _user32.CallWindowProcW.restype = ctypes.c_ssize_t
    _user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM]
    _user32.MonitorFromWindow.restype = wintypes.HANDLE
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    _user32.GetDpiForWindow.restype = ctypes.c_uint
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL
    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

    class _MINMAXINFO(ctypes.Structure):
        _fields_ = [("ptReserved", wintypes.POINT), ("ptMaxSize", wintypes.POINT),
                    ("ptMaxPosition", wintypes.POINT), ("ptMinTrackSize", wintypes.POINT),
                    ("ptMaxTrackSize", wintypes.POINT)]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    _WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM)
    _old_proc = 0
    _our_proc = None      # keeps the callback alive for the life of the process


def _is_maximized(hwnd) -> bool:
    return _IS_WINDOWS and hwnd is not None and bool(_user32.IsZoomed(hwnd))


def _fill_minmax(hwnd, lparam) -> None:
    """Maximise to the work area — a frameless window otherwise covers the taskbar."""
    info = ctypes.cast(lparam, ctypes.POINTER(_MINMAXINFO)).contents
    monitor = _user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    screen = _MONITORINFO()
    screen.cbSize = ctypes.sizeof(_MONITORINFO)
    if _user32.GetMonitorInfoW(monitor, ctypes.byref(screen)):
        work, whole = screen.rcWork, screen.rcMonitor
        info.ptMaxPosition.x = work.left - whole.left
        info.ptMaxPosition.y = work.top - whole.top
        info.ptMaxSize.x = work.right - work.left
        info.ptMaxSize.y = work.bottom - work.top
    scale = (_user32.GetDpiForWindow(hwnd) or 96) / 96
    info.ptMinTrackSize.x = round(_MIN_SIZE[0] * scale)
    info.ptMinTrackSize.y = round(_MIN_SIZE[1] * scale)


def _window_proc(hwnd, msg, wparam, lparam):
    if msg == _WM_NCCALCSIZE:
        # The client area is the whole window, so the sizing frame never shows.
        # wParam FALSE carries a plain RECT; TRUE carries NCCALCSIZE_PARAMS, whose
        # first rectangle is the proposed client rect.
        if not wparam:
            rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
            _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return 0
    if msg == _WM_GETMINMAXINFO:
        _fill_minmax(hwnd, lparam)
        return 0
    return _user32.CallWindowProcW(_old_proc, hwnd, msg, wparam, lparam)


def _install_native_chrome(api: "_DesktopApi") -> None:
    """Give the frameless window the frame's resize edges and a work-area maximise."""
    if not _IS_WINDOWS:
        return
    hwnd = 0
    for _ in range(100):               # wait until the form has actually been shown
        hwnd = _user32.FindWindowW(None, TITLE)
        if hwnd and _user32.IsWindowVisible(hwnd):
            break
        time.sleep(0.05)
    if not hwnd:
        return
    api.hwnd = hwnd
    global _old_proc, _our_proc
    _our_proc = _WNDPROC(_window_proc)
    _old_proc = _user32.SetWindowLongPtrW(
        hwnd, _GWLP_WNDPROC, ctypes.cast(_our_proc, ctypes.c_void_p).value)
    if not _old_proc:
        _our_proc = None
        api.hwnd = None
        return
    style = _user32.GetWindowLongPtrW(hwnd, _GWL_STYLE)
    # Never write WS_VISIBLE back: the form may be shown between these two calls.
    _user32.SetWindowLongPtrW(hwnd, _GWL_STYLE,
                              (style | _WS_THICKFRAME) & ~_WS_VISIBLE)
    _user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                         _SWP_FRAMECHANGED | _SWP_NOMOVE | _SWP_NOSIZE
                         | _SWP_NOZORDER | _SWP_NOACTIVATE)
    _user32.ShowWindow(hwnd, 5)        # SW_SHOW, in case the race lost anyway


class _DesktopApi:
    """The JS bridge behind the custom minimise, maximise and close buttons."""

    def __init__(self) -> None:
        self.hwnd = None

    @staticmethod
    def _window():
        try:
            import webview

            return webview.windows[0] if webview.windows else None
        except Exception:
            return None

    def state(self) -> dict:
        return {"available": True, "maximized": _is_maximized(self.hwnd),
                "resizable": bool(self.hwnd)}

    def minimize(self) -> None:
        if self.hwnd:
            _user32.ShowWindow(self.hwnd, 6)  # SW_MINIMIZE
        elif (window := self._window()) is not None:
            window.minimize()

    def toggle_maximize(self) -> bool:
        if self.hwnd:
            _user32.ShowWindow(self.hwnd, 9 if _is_maximized(self.hwnd) else 3)
            return _is_maximized(self.hwnd)
        window = self._window()
        if window is None:
            return False
        # pywebview exposes maximize() on Windows/Linux and fullscreen on macOS.
        try:
            if hasattr(window, "maximize"):
                window.maximize()
            else:
                window.toggle_fullscreen()
        except Exception:
            return False
        return True

    def close(self) -> None:
        if self.hwnd:
            _user32.PostMessageW(self.hwnd, _WM_CLOSE, 0, 0)
        elif (window := self._window()) is not None:
            window.destroy()

    def position(self) -> dict:
        if self.hwnd:
            rect = wintypes.RECT()
            _user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
            return {"x": rect.left, "y": rect.top}
        window = self._window()
        if window is not None:
            try:
                return {"x": int(window.x), "y": int(window.y)}
            except Exception:
                pass
        return {"x": 0, "y": 0}

    def move_to(self, x, y) -> None:
        if self.hwnd:
            _user32.SetWindowPos(self.hwnd, 0, int(x), int(y), 0, 0,
                                 _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE)
            return
        window = self._window()
        if window is not None:
            try:
                window.move(int(x), int(y))
            except Exception:
                pass

    def bounds(self) -> dict:
        """The window's outer rectangle in physical pixels, and its minimum size."""
        if not self.hwnd:
            return {"x": 0, "y": 0, "w": 0, "h": 0, "min_w": 0, "min_h": 0}
        rect = wintypes.RECT()
        _user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        scale = (_user32.GetDpiForWindow(self.hwnd) or 96) / 96
        return {"x": rect.left, "y": rect.top, "w": rect.right - rect.left,
                "h": rect.bottom - rect.top, "min_w": round(_MIN_SIZE[0] * scale),
                "min_h": round(_MIN_SIZE[1] * scale)}

    def resize_to(self, x, y, w, h) -> None:
        """Set the outer rectangle. The page drives edge resizing with this, as it drives
        the titlebar drag: the WebView2 child window owns the mouse over the whole client
        area, so the system's own sizing loop never sees a drag that starts there."""
        if self.hwnd:
            _user32.SetWindowPos(self.hwnd, 0, int(x), int(y), int(w), int(h),
                                 _SWP_NOZORDER | _SWP_NOACTIVATE)

    def open_url(self, url: str) -> bool:
        """Open a release page in the default browser; nothing else is allowed."""
        target = str(url or "")
        if not target.startswith("https://github.com/YZhao196/GridFinance/releases/"):
            return False
        import webbrowser

        return bool(webbrowser.open(target))


def _log(data_dir: Path | None = None):
    try:
        from finance_tool import paths

        data_dir = Path(data_dir) if data_dir is not None else paths.DATA_DIR
        data_dir.mkdir(parents=True, exist_ok=True)
        return open(data_dir / "gridfinance.log", "a", encoding="utf-8", buffering=1)
    except Exception:
        return None


def _server(args):
    from finance_tool.webapp import DEFAULT_PORT, Server

    data_dir, today, factory = args.data_dir, None, None
    if args.demo:
        from finance_tool.demo import TODAY, demo_store

        data_dir = Path(tempfile.mkdtemp(prefix="gridfinance-demo-"))
        today = TODAY

        def factory():
            store = demo_store(TODAY, data_dir=data_dir)
            store.save()
            return store

    server = Server(data_dir, port=args.port or DEFAULT_PORT, today=today,
                    store_factory=factory)
    server.demo_dir = data_dir if args.demo else None
    threading.Thread(target=server.serve_forever, daemon=True,
                     name="gridfinance-http").start()
    return server


def _window(server, url: str) -> None:
    """Run the UI in a native webview window; return when the user closes it."""
    import webview

    api = _DesktopApi()
    webview.create_window(
        TITLE,
        url,
        width=1440,
        height=900,
        min_size=(1024, 640),
        background_color="#0b0b0b",
        text_select=True,
        confirm_close=False,
        frameless=True,
        easy_drag=False,
        js_api=api,
    )
    # The Windows edge-resize hook needs the native handle; on macOS pywebview's own
    # window manager handles movement and the API falls back to its methods.
    webview.start(_install_native_chrome, (api,))


def _message(text: str) -> None:
    if sys.stderr is not None and sys.stderr.isatty():
        print(text, file=sys.stderr)  # launched from a terminal: say it there, no blocking dialog
        return
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, "GridFinance", 0x10)
    elif sys.platform == "darwin":
        # osascript is present on every macOS install; the text is fixed and escaped.
        import subprocess

        safe = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
        subprocess.run(
            ["osascript", "-e",
             f'display alert "GridFinance" message "{safe}" as critical buttons {{"OK"}}'],
            check=False, capture_output=True, timeout=30,
        )


def _runtime_hint() -> str:
    if sys.platform == "darwin":
        return ("The macOS system WebKit runtime is required for the desktop window. "
                "Update macOS, then start GridFinance again.")
    return ("Microsoft Edge WebView2 Runtime is required for the desktop window. "
            "Install the Evergreen runtime from "
            "https://developer.microsoft.com/microsoft-edge/webview2/ "
            "and start GridFinance again.")


def _parse_args(argv=None):
    from finance_tool import paths
    from finance_tool.webapp import DEFAULT_PORT

    parser = argparse.ArgumentParser(prog="GridFinance")
    parser.add_argument("--data-dir", type=Path, default=paths.DATA_DIR)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--demo", action="store_true",
                        help="run on a throwaway copy of the demo data")
    parser.add_argument("--no-browser", action="store_true",
                        help="serve only; do not open the desktop window")
    return parser.parse_args(argv)


def main() -> None:
    try:
        args = _parse_args()
    except ImportError as exc:  # a broken install: say so rather than die with a traceback
        _message(f"GridFinance could not start.\n\n{type(exc).__name__}: {exc}")
        raise SystemExit(1) from exc
    # A throwaway demo run leaves no log in the real data folder.
    stream = None if args.demo else _log(args.data_dir)
    if stream is not None:
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream

    in_window = False
    try:
        from finance_tool.webapp import launch_hint

        server = _server(args)
        url = server.url
        # The launch URL carries the per-launch token in its fragment. It is handed to the
        # WebView directly, never printed: in a windowed build stdout is data/gridfinance.log.
        print(launch_hint(server.port, server.app.data_dir))
        try:
            if args.no_browser:
                threading.Event().wait()
            else:
                in_window = True
                _window(server, url)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                server.httpd.shutdown()
            except Exception:
                pass
            server.close()
            if server.demo_dir:
                shutil.rmtree(server.demo_dir, ignore_errors=True)
    except SystemExit:
        raise
    except BaseException as exc:
        traceback.print_exc()
        if sys.stderr is not None:
            sys.stderr.flush()
        log = args.data_dir / "gridfinance.log"
        # No log exists when the data folder itself could not be created: say nothing then.
        # A demo run writes no log at all.
        pointer = f"The details are in {log}.\n\n" if not args.demo and log.is_file() else ""
        in_use = isinstance(exc, OSError) and exc.errno in (98, 48, 10048)  # EADDRINUSE
        detail = (f"Port {args.port or DEFAULT_PORT} is already in use; GridFinance may already be running."
                  if in_use else
                  _runtime_hint() if in_window else f"{type(exc).__name__}: {exc}")
        _message("GridFinance could not start.\n\n" + pointer + detail)
        raise


if __name__ == "__main__":
    main()
