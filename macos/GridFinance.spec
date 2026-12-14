# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the macOS app bundle.

One folder inside ``GridFinance.app``: the store lives in ``~/Library/Application
Support/GridFinance`` (see ``paths.py``), not inside the bundle, so replacing the app on
the next install leaves the ledger alone. The DMG that wraps this bundle is made by
``scripts/build_macos.sh``.
"""

import os
import tomllib

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.dirname(SPECPATH)

try:
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as handle:
        VERSION = tomllib.load(handle)["project"]["version"]
except Exception:
    VERSION = os.environ.get("GRIDFINANCE_VERSION", "0.0.0")

datas = [
    (os.path.join(ROOT, "finance_tool", "static"), "finance_tool/static"),
    (os.path.join(ROOT, "windows", "GridFinance.png"), "."),
    (os.path.join(ROOT, "LICENSE"), "."),
    (os.path.join(ROOT, "README.md"), "."),
    (os.path.join(ROOT, "CHANGELOG.md"), "."),
    (os.path.join(ROOT, "PRIVACY.md"), "."),
    (os.path.join(ROOT, "TERMS.md"), "."),
    (os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), "."),
    (os.path.join(ROOT, "licenses"), "licenses"),
]
binaries = []
hiddenimports = []

# The provider SDKs and the webview are imported lazily, so PyInstaller cannot see them.
# Their modules go into the PYZ; copying every .py as a data file as well would ship a
# second, readable copy of each SDK (about 28 MB for anthropic and openai alone).
# pythonnet/clr_loader are Windows-only and are deliberately absent.
for package in ("anthropic", "openai", "webview"):
    try:
        extra_datas, extra_binaries, extra_imports = collect_all(
            package, include_py_files=False)
    except Exception as exc:
        raise RuntimeError(
            f"the build is missing {package}; install the [all] extra before packaging"
        ) from exc
    datas += extra_datas
    binaries += extra_binaries
    hiddenimports += extra_imports

# Both are imported only inside functions, so name their entry modules explicitly.
try:
    import pdfplumber  # noqa: F401
    import mcp  # noqa: F401
except ImportError as exc:
    raise RuntimeError(
        "the build is missing pdfplumber or mcp; install the [all] extra before packaging"
    ) from exc
hiddenimports += ["finance_tool.mcp_server", "pdfplumber", "webview.platforms.cocoa"]
try:
    # mcp 2 renamed FastMCP to MCPServer; import only the module this app uses rather
    # than collecting the whole package and every transport it offers.
    import mcp.server.mcpserver  # noqa: F401
except ImportError:
    hiddenimports += ["mcp.server.fastmcp"]
else:
    hiddenimports += ["mcp.server.mcpserver"]

excludes = [
    # pdfplumber's renderer is imported only by Page.to_image, which this app never
    # calls: text and tables come from pdfminer. PIL and PDFium would otherwise add
    # ~22 MB and two native parsers for images nobody renders.
    "PIL", "pypdfium2", "pypdfium2_raw", "pdfplumber.display",
    # The stdio server never uses the CLI, the client's OAuth helpers, or the HTTP
    # server's uvicorn runner. starlette/sse_starlette/cryptography stay: mcp 2 imports
    # them at module level even for a stdio server.
    "mcp.cli", "mcp.client.auth", "jwt", "pyjwt", "jsonschema",
    "jsonschema_specifications", "rpds", "uvicorn", "multipart",
    "python_multipart", "setuptools", "pkg_resources",
    # No Qt or Tk in the app; pywebview uses Cocoa and WebKit here.
    "PyQt6", "PySide6", "tkinter",
]

icon = os.path.join(SPECPATH, "GridFinance.icns")
# Entitlements only apply to a real signing identity; an unsigned build is ad-hoc signed
# by PyInstaller and then by the build script.
identity = os.environ.get("MACOS_SIGN_IDENTITY") or None
entitlements = os.path.join(SPECPATH, "entitlements.plist") if identity else None
# A build-only override lets the packaging self-test use the same analysis, hidden imports
# and excludes as the real app without adding a diagnostic mode to the app itself.
ENTRY = os.environ.get("GRIDFINANCE_ENTRY") or os.path.join(ROOT, "scripts", "desktop.py")

a = Analysis(
    [ENTRY],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GridFinance",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=identity,
    entitlements_file=entitlements,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GridFinance",
)
app = BUNDLE(
    coll,
    name="GridFinance.app",
    icon=icon if os.path.exists(icon) else None,
    bundle_identifier="io.github.yzhao196.gridfinance",
    info_plist={
        "CFBundleName": "GridFinance",
        "CFBundleDisplayName": "GridFinance",
        "CFBundleIdentifier": "io.github.yzhao196.gridfinance",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSApplicationCategoryType": "public.app-category.finance",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "NSHumanReadableCopyright": "Copyright © 2026 Yong Zhao. All rights reserved.",
        # The window loads the loopback server over http://127.0.0.1. ATS permits local
        # networking with this exception; nothing else may be loaded.
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    },
)
