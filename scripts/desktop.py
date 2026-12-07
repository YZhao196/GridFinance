"""Entry point for the packaged Windows app.

The UI is served by the loopback API and rendered in a native WebView2 window, not the
default browser. The window is the application: closing it stops the server and the
process. ``--no-browser`` runs the server alone for headless use and automation.
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import tempfile
import threading
import traceback
from pathlib import Path


def _log():
    try:
        from finance_tool import paths

        paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
        return open(paths.DATA_DIR / "gridfinance.log", "a", encoding="utf-8", buffering=1)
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
    threading.Thread(target=server.serve_forever, daemon=True,
                     name="gridfinance-http").start()
    return server


def _window(server, url: str) -> None:
    """Run the UI in a native WebView2 window; return when the user closes it."""
    import webview

    webview.create_window(
        "GridFinance",
        url,
        width=1440,
        height=900,
        min_size=(1024, 640),
        background_color="#0b0b0b",
        text_select=True,
        confirm_close=False,
    )
    webview.start()


def _message(text: str) -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, "GridFinance", 0x10)


def main() -> None:
    stream = _log()
    if stream is not None:
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream

    try:
        from finance_tool import paths
        from finance_tool.webapp import DEFAULT_PORT

        parser = argparse.ArgumentParser(prog="GridFinance")
        parser.add_argument("--data-dir", type=Path, default=paths.DATA_DIR)
        parser.add_argument("--port", type=int, default=DEFAULT_PORT)
        parser.add_argument("--demo", action="store_true",
                            help="run on a throwaway copy of the demo data")
        parser.add_argument("--no-browser", action="store_true",
                            help="serve only; do not open the desktop window")
        args = parser.parse_args()

        server = _server(args)
        url = server.url
        print(f"GridFinance on {url}  (data: {args.data_dir})")
        try:
            if args.no_browser:
                threading.Event().wait()
            else:
                _window(server, url)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                server.httpd.shutdown()
            except Exception:
                pass
            server.close()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        if sys.stderr is not None:
            sys.stderr.flush()
        _message("GridFinance could not start.\n\n"
                 "The details are in data\\gridfinance.log beside the app.\n\n"
                 "Microsoft Edge WebView2 Runtime is required for the desktop window.")
        raise


if __name__ == "__main__":
    main()
