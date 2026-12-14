"""The macOS installer is a build script plus a spec; both are checked here.

The suite runs on Windows and Linux too, so it verifies the packaging inputs rather than
building a bundle it cannot build. CI builds the real DMG on macOS.
"""

from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_macos_spec_builds_an_app_bundle_from_the_desktop_entry():
    spec = (ROOT / "macos" / "GridFinance.spec").read_text(encoding="utf-8")

    assert '"scripts", "desktop.py"' in spec
    assert "BUNDLE(" in spec and 'name="GridFinance.app"' in spec
    assert "io.github.yzhao196.gridfinance" in spec
    assert "NSAllowsLocalNetworking" in spec
    assert "entitlements.plist" in spec
    assert '"pythonnet"' not in spec, "pythonnet is Windows-only"
    compile(spec, "GridFinance.spec", "exec")


def test_the_macos_build_makes_a_dmg_and_can_sign_and_notarise():
    script = (ROOT / "scripts" / "build_macos.sh").read_text(encoding="utf-8")

    for tool in ("iconutil", "hdiutil", "codesign", "notarytool", "stapler", "sips"):
        assert tool in script
    assert "MACOS_SIGN_IDENTITY" in script
    assert "MACOS_NOTARY_PROFILE" in script
    assert "ad-hoc" in script


def test_ci_builds_the_macos_installer_on_a_mac():
    workflow = (ROOT / ".github" / "workflows" / "macos.yml").read_text(encoding="utf-8")

    assert "runs-on: macos-latest" in workflow
    assert "scripts/build_macos.sh" in workflow
    assert "upload-artifact" in workflow
    assert "GridFinance-*-macos-*.dmg" in workflow


def test_the_macos_icon_source_is_a_large_square_png():
    data = (ROOT / "windows" / "GridFinance-1024.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])

    assert (width, height) == (1024, 1024), "sips needs a 1024px source for 512@2x"
