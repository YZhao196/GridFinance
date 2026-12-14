# Third-party notices

GridFinance is proprietary software. Copyright © 2026 Yong Zhao. All rights reserved.
The application is distributed with the open-source components below. Their licences
apply to those components; they do not grant any rights in GridFinance itself.

The full licence texts are in [`licenses/`](licenses/). Python packages installed as
optional extras also ship their own `*.dist-info/licenses` files inside the packaged
app; those files are part of this notice.

## Frontend

| Component | Licence | Notice |
|---|---|---|
| [Preact](https://preactjs.com/) | MIT | Copyright © 2015-present Jason Miller — `licenses/MIT-preact.txt` |
| [@preact/signals](https://preactjs.com/guide/v10/signals/) | MIT | Copyright © 2022-present Preact Team — `licenses/MIT-preact-signals.txt` |
| [anime.js](https://animejs.com/) | MIT | Copyright © 2025 Julian Garnier — `licenses/MIT-animejs.txt` |
| [Inter](https://rsms.me/inter/) | SIL Open Font License 1.1 | Copyright © 2016 The Inter Project Authors — `licenses/OFL-Inter.txt` |
| [IBM Carbon icons](https://github.com/carbon-design-system/carbon/tree/main/packages/icons) | Apache License 2.0 | Copyright IBM Corp. The icon files were modified for this application: paths are normalised to a 32 × 32 view box and rendered through CSS masks. — `licenses/Apache-2.0.txt` |
| [pywebview](https://pywebview.flowrl.com/) | BSD 3-Clause | Copyright © 2014-2017 Roman Sirokov — `licenses/BSD-3-pywebview.txt` |
| [pythonnet](https://pythonnet.github.io/) | MIT | Windows only — `licenses/MIT-pythonnet.txt` |
| [clr-loader](https://github.com/pythonnet/clr-loader) | MIT | Windows only — `licenses/MIT-clr-loader.txt` |
| [pyobjc](https://pyobjc.readthedocs.io/) | MIT | macOS only, installed as pywebview's Cocoa bridge; its `*.dist-info/licenses` file is included in the app. |
| Microsoft Edge WebView2 | Microsoft software licence | The runtime is part of Windows or installed separately by Microsoft; GridFinance does not redistribute it. Microsoft's terms apply. |
| WKWebView / WebKit | Apple system framework | Part of macOS; GridFinance does not redistribute it. Apple's terms apply. |

## Packaged runtime

| Component | Licence | Notice |
|---|---|---|
| CPython 3.13 | Python Software Foundation License 2.0 | `licenses/PSF-2.0-Python.txt` |
| OpenSSL 3 | Apache License 2.0 | `licenses/Apache-2.0.txt` |
| Tcl/Tk | BSD-style | `licenses/Tcl-Tk.txt` |
| PyInstaller | GPL-2.0-or-later with the bootloader exception | `licenses/PyInstaller-COPYING.txt` |
| Inno Setup | Inno Setup licence | Used to build the installer; no attribution is required by its licence. |

## Optional Python packages

The app is distributed with some or all of: `anthropic`, `openai`, `pdfplumber`,
`pdfminer.six`, `pypdf`, `mcp` and their transitive dependencies. They are licensed under
Apache-2.0, MIT or BSD terms; each package's `*.dist-info/licenses` directory is included
in the installed application under `_internal/`. The MCP Python SDK is MIT
(`licenses/MIT-mcp.txt`).

## Trademarks

Redbark is a trademark of its owner. Bank and product names appearing in sample data or
screenshots are used descriptively and belong to their respective owners. IBM and Carbon
are trademarks of IBM Corp.; their use here is only to identify the icon set.

## Source of this notice

If a component is missing from this list, please open an issue at
<https://github.com/YZhao196/GridFinance> so the notice can be corrected.
