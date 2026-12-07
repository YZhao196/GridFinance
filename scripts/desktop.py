"""Entry point for the packaged Windows app.

The app is a loopback web server, so the packaged build keeps a small control window open:
it opens the browser, shows where the data lives, and gives the server a Quit button.
Closing the last browser tab does not stop it; Quit does.
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import tempfile
import threading
import traceback
import webbrowser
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


def _control(server, url: str, data_dir: Path) -> None:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("GridFinance")
    root.resizable(False, False)
    try:
        icon = Path(getattr(sys, "_MEIPASS", "")) / "GridFinance.png"
        if icon.is_file():
            root.iconphoto(True, tk.PhotoImage(file=str(icon)))
    except Exception:
        pass
    frame = tk.Frame(root, padx=18, pady=14)
    frame.pack(fill="both", expand=True)
    tk.Label(frame, text="GridFinance is running", font=("Segoe UI", 12, "bold"),
             anchor="w").pack(fill="x")
    tk.Label(frame, text=url, fg="#0f62fe", anchor="w").pack(fill="x", pady=(2, 8))
    tk.Label(frame, text=f"Data: {data_dir}", fg="#555", anchor="w").pack(fill="x")

    buttons = tk.Frame(frame)
    buttons.pack(fill="x", pady=(14, 0))

    def open_browser():
        webbrowser.open(url)

    def open_data():
        try:
            import os
            os.startfile(data_dir)
        except Exception:
            messagebox.showinfo("GridFinance", str(data_dir))

    def quit_app():
        if not messagebox.askyesno("Quit GridFinance",
                                   "Stop GridFinance?\n\nYour data is saved."):
            return
        for button in buttons.winfo_children():
            button.configure(state="disabled")
        try:
            server.httpd.shutdown()
            server.close()
        finally:
            root.destroy()

    tk.Button(buttons, text="Open in browser", command=open_browser,
              default="active").pack(side="left")
    tk.Button(buttons, text="Data folder", command=open_data).pack(side="left", padx=6)
    tk.Button(buttons, text="Quit", command=quit_app).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.mainloop()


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
        parser.add_argument("--no-browser", action="store_true")
        args = parser.parse_args()

        server = _server(args)
        url = f"http://127.0.0.1:{server.port}"
        print(f"GridFinance on {url}  (data: {args.data_dir})")
        if not args.no_browser:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        _control(server, url, args.data_dir)
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        if sys.stderr is not None:
            sys.stderr.flush()
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None,
                "GridFinance could not start.\n\n"
                "The details are in data\\gridfinance.log beside the app.",
                "GridFinance",
                0x10,
            )
        raise


if __name__ == "__main__":
    main()
