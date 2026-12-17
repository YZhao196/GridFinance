"""The desktop window bridge: edges map to Win32 hit tests, and it degrades quietly."""

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "desktop.py"


def _module():
    spec = importlib.util.spec_from_file_location("gridfinance_desktop", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_edges_map_to_the_win32_hit_test_codes():
    mod = _module()

    assert mod._HT == {"left": 10, "right": 11, "top": 12, "topleft": 13,
                       "topright": 14, "bottom": 15, "bottomleft": 16,
                       "bottomright": 17}


def test_the_api_reports_itself_when_there_is_no_native_window():
    api = _module()._DesktopApi()

    assert api.state() == {"available": True, "maximized": False, "resizable": False}


def test_window_calls_without_a_native_window_are_no_ops():
    mod = _module()
    api = mod._DesktopApi()

    api.move_to(10, 20)
    api.begin_resize("left")
    api.begin_resize("not an edge")
    api.minimize()
    api.close()

    assert api.position() == {"x": 0, "y": 0}
    assert api.state()["maximized"] is False


def test_only_release_pages_may_be_opened():
    api = _module()._DesktopApi()

    assert api.open_url("https://example.com/release") is False
    assert api.open_url("https://github.com/YZhao196/GridFinance") is False
    assert api.open_url("file:///C:/Windows/system32/calc.exe") is False


def test_the_startup_hint_names_the_platforms_runtime(monkeypatch):
    mod = _module()
    monkeypatch.setattr(mod.sys, "platform", "darwin")
    assert "WebKit" in mod._runtime_hint()
    monkeypatch.setattr(mod.sys, "platform", "win32")
    assert "WebView2" in mod._runtime_hint()


def test_startup_failures_name_the_cause_and_demo_logs_nothing_in_the_real_folder(
        tmp_path, monkeypatch, capsys):
    import pytest

    mod = _module()
    shown = []
    monkeypatch.setattr(mod, "_message", shown.append)
    monkeypatch.setenv("GRIDFINANCE_DATA_DIR", str(tmp_path / "real"))
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(sys, "argv", ["desktop", "--data-dir", str(blocker), "--no-browser"])
    with pytest.raises(Exception):
        mod.main()
    assert "WebView2" not in shown[0] and "FileExistsError" in shown[0]
    assert "details are in" not in shown[0]  # no log can exist inside a file

    shown.clear()
    monkeypatch.setattr(mod, "_server", lambda args: (_ for _ in ()).throw(OSError("boom")))
    monkeypatch.setattr(sys, "argv", ["desktop", "--demo", "--no-browser"])
    with pytest.raises(OSError):
        mod.main()
    assert "boom" in shown[0] and "WebView2" not in shown[0]
    assert not (tmp_path / "real").exists()


def test_main_starts_serves_and_cleans_up_a_demo_run(tmp_path, monkeypatch, capsys):
    """Run main() for real (only the native window is stubbed): the launch must not crash."""
    import urllib.request

    mod = _module()
    seen = {}

    def window(server, url):
        seen["demo_dir"] = server.demo_dir
        seen["status"] = urllib.request.urlopen(f"http://127.0.0.1:{server.port}/").status
        seen["token_in_url"] = "token=" in url

    monkeypatch.setattr(mod, "_window", window)
    monkeypatch.setattr(sys, "argv", ["desktop", "--demo", "--port", "0"])
    mod.main()
    assert seen["status"] == 200 and seen["token_in_url"]
    assert not Path(seen["demo_dir"]).exists()  # a demo run leaves nothing behind
    assert "token=" not in capsys.readouterr().out  # the launch token is never printed


def test_a_broken_install_shows_the_dialog_not_a_traceback(monkeypatch):
    import pytest

    mod = _module()
    shown = []
    monkeypatch.setattr(mod, "_message", shown.append)
    monkeypatch.setattr(mod, "_parse_args", lambda argv=None: (_ for _ in ()).throw(
        ModuleNotFoundError("No module named 'finance_tool'")))
    with pytest.raises(SystemExit):
        mod.main()
    assert "could not start" in shown[0] and "finance_tool" in shown[0]
