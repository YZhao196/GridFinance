# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows app.

One folder, not one file: the store lives beside the executable and an uninstaller must be
able to remove the program without touching data it did not install.
"""

import os

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.dirname(SPECPATH)

datas = [
    (os.path.join(ROOT, "finance_tool", "static"), "finance_tool/static"),
    (os.path.join(ROOT, "windows", "GridFinance.png"), "."),
]
binaries = []
hiddenimports = []

# The provider SDKs and the PDF reader are imported lazily, so PyInstaller cannot see them.
for package in ("anthropic", "openai", "pdfplumber", "mcp"):
    try:
        extra_datas, extra_binaries, extra_imports = collect_all(package)
    except Exception:
        continue
    datas += extra_datas
    binaries += extra_binaries
    hiddenimports += extra_imports

version_file = os.path.join(ROOT, "build", "win", "version_info.txt")

a = Analysis(
    [os.path.join(ROOT, "scripts", "desktop.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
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
    icon=os.path.join(SPECPATH, "GridFinance.ico"),
    version=version_file if os.path.exists(version_file) else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GridFinance",
)
