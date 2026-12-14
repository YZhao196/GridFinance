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
    assert "GridFinance-macos-*.dmg" in workflow


def test_both_specs_drop_duplicate_source_and_unused_pdf_mcp_code():
    for path in (ROOT / "windows" / "GridFinance.spec",
                 ROOT / "macos" / "GridFinance.spec"):
        spec = path.read_text(encoding="utf-8")

        # The SDK modules belong in the PYZ; a second copy of every .py is 28 MB.
        assert "include_py_files=False" in spec
        assert '"pdfplumber", "mcp"' not in spec
        # The PDF renderer is never reached: text and tables use pdfminer.
        assert '"PIL", "pypdfium2"' in spec
        assert '"pdfplumber.display"' in spec
        # Only the stdio server's module is imported; the full package is not collected.
        assert '"mcp.server.mcpserver"' in spec
        assert '"uvicorn"' in spec and '"jsonschema"' in spec
        # A build-only entry override lets the packaging self-test reuse this analysis.
        assert "GRIDFINANCE_ENTRY" in spec
        compile(spec, path.name, "exec")


def test_the_macos_icon_source_is_a_large_square_png():
    data = (ROOT / "windows" / "GridFinance-1024.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])

    assert (width, height) == (1024, 1024), "sips needs a 1024px source for 512@2x"
