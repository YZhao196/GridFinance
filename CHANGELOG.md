# Changelog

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
- **Packaging and safety.** The wheel ships the built frontend; the server refuses any
  non-loopback bind; existing twelve-column layouts migrate once to dot units.
