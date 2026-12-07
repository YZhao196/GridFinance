# Changelog

## 0.3.2 — 2026-12-07

- **Windows app and installer.** `scripts/build_windows.ps1` builds a self-contained
  PyInstaller app (Python, the frontend, PDF import, the AI SDKs and MCP) and an Inno Setup
  per-user installer with a Start Menu shortcut. Data lives beside the executable and
  survives uninstall. Both files are Authenticode-signed; with no certificate the build
  self-signs, and `-Pfx` accepts a CA-issued certificate.
- **Bring your own external models.** The assistant now offers Anthropic, OpenAI, DeepSeek,
  OpenRouter, a **Custom (OpenAI-compatible)** endpoint and local Ollama. *List models*
  reads each provider's catalogue with your saved key, not just Ollama's.
- **Installed wheels keep data out of site-packages.** A pip install now stores data in
  `%LOCALAPPDATA%\GridFinance` (or the platform equivalent), so upgrades and uninstalls
  cannot take the ledger with the code. Checkouts still keep `data/` in the repository.
- **Docs and tests.** Provider discovery, custom-endpoint validation and the installed
  data-path rule are covered by tests.

## 0.3.1 — 2026-12-07

- **Licence file.** The proprietary "all rights reserved" terms now ship as `LICENSE`
  (also inside the wheel) instead of only in the README.
- **Python 3.11 and 3.12.** The suite passes on 3.11, 3.12 and 3.13; `requires-python`
  is now `>=3.11` and CI runs the matrix.
- **Screenshots.** The README shows the dashboard, the add-widget gallery and the
  spreadsheet view.
- **Packaging.** Distribution metadata is complete (readme, author, licence, source URL,
  classifiers); the built wheel and sdist pass `twine check`.

## 0.3.0 — 2026-12-04

The first release with a frontend.

- **Web app.** A Preact + TypeScript frontend, built into `finance_tool/static/` and served
  by `python -m finance_tool.webapp` on loopback. No Node or Qt at runtime.
- **Square dot-grid canvas.** A 40px dot grid where a tile step is exactly one dot: one
  icon grip to drag, a corner to resize, live settle preview, sideways overlaps trim the
  neighbour from the incoming side, dropped tiles keep their row, and canvas space grows
  with a drag and is only reclaimed once scrolled out of view.
- **All 50 built-in tiles**, plus custom/AI tiles, with the mockup's bands, popouts, palettes,
  menus and keyboard routes.
- **Assistant.** In-app and popout chat with markdown, thinking, tool toggles, edit/delete/
  retry, plus Anthropic, OpenAI and Ollama providers and proposal approve/undo.
- **Review queue** with AI suggestions from a description, bulk accept, and rules.
- **Spreadsheets** with filters, editing, undo and XLSX export.
- **Motion.** anime.js drives count-ups, chart/grid reveals, tile entrances and removals,
  and toasts; mockup timings are preserved and reduced-motion is honoured.
- **Packaging and safety.** The wheel ships the built frontend and the licence; the server
  refuses any non-loopback bind; existing twelve-column layouts migrate once to dot units.
- **Python 3.11–3.13.** The suite passes on all three (CI matrix); Windows remains the
  supported platform for encrypted secrets.
