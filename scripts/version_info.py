"""Write the PyInstaller version resource for the current version.

Called by scripts/build_windows.ps1 so the executable's Properties tab matches the app.
"""

from __future__ import annotations

import sys
from pathlib import Path

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={nums},
    prodvers={nums},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Yong Zhao'),
        StringStruct('FileDescription', 'GridFinance'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'GridFinance'),
        StringStruct('LegalCopyright', 'Copyright (c) 2026 Yong Zhao. All rights reserved.'),
        StringStruct('OriginalFilename', 'GridFinance.exe'),
        StringStruct('ProductName', 'GridFinance'),
        StringStruct('ProductVersion', '{version}'),
      ]),
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])]),
  ],
)
"""


def main() -> None:
    version = sys.argv[1] if len(sys.argv) > 1 else "0.0.0"
    parts = [int(p) for p in version.split(".") if p.isdigit()]
    numbers = tuple((parts + [0, 0, 0, 0])[:4])
    out = Path("build/win/version_info.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TEMPLATE.format(nums=numbers, version=version), encoding="utf-8")
    print(f"wrote {out} for {version}")


if __name__ == "__main__":
    main()
