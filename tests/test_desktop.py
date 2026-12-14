"""The desktop window bridge: edges map to Win32 hit tests, and it degrades quietly."""

import importlib.util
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
