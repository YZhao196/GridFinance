# Changelog

## Unreleased

- **Review of the redesign and Documents work.** Due soon and Renewal timeline show the due
  date; net worth says which reading it compares with; foreign balances show their currency
  and are marked as outside the total; custom tiles stop formatting counts as money; editing
  or retrying an older chat message asks before deleting later turns; a hand-paid bill's
  look-alike pending row is dropped once its posted twin arrives, so it is not counted twice.
- **File attachments.** Attach PDFs, images and text files to a chat message by button, drop or
  paste, or pick a kept document. While a conversation holds a file, or has read a document's
  name or note, every change the assistant wants to make waits for your approval, even in Auto
  mode.
- **Documents page.** Keep tax papers, insurance, receipts and warranties, with a category, a
  note and an expiry date that shows under Notifications a month ahead. Deleted files stay in a
  bin for 30 days. Two more tools: `list_documents` and `save_document`. The store schema is now
  version 7.
- **Assistant redesign.** The AI chat tile and drawer are one component with Chat, Tasks,
  Changes and Tools tabs, an At a glance column, live steps in plain words, and a Stop that
  ends the run on the server. Changes made in Auto mode can now be undone, waiting changes
  say what they will do, and two tools were added: `save_goal` and `update_bill`.
- **Assistant fixes.** A provider error after the assistant has made changes keeps the
  record instead of inviting a resend that would repeat them; profile additions can be
  undone, and no longer approve edits made to the
  profile outside the app; up to 200 changes are kept for undo (was 20); and a remote Ollama server no
  longer counts as this computer, so it needs the SQL opt-in like other remote providers.

## 0.4.0 — 2026-12-19

Highlights: a QA sweep that reproduced 76 defects and fixed most of them, a stalled AI provider or feed can
no longer freeze the app, undo of approved AI changes survives a restart, bulk edits in
Spreadsheets are one request, and a UI/UX pass for clipping, focus and contrast.

- **A stalled AI provider or feed no longer blocks the app.** Chat, classify, model lookup,
  the key test and sync make their network call off the single store thread and commit the
  result back afterwards, so other requests and writes keep answering. The AI SDK clients
  now make **no automatic retry**: a stalled call fails after the 60 s read timeout
  (previously one retry could double that to about two minutes). A transient 429 or 5xx is
  reported once and the person can send again.
- **Undo of approved AI changes is durable and precise.** The record of which fields a
  change touched is stored with the data and survives a restart (kept 24 hours, last 20).
  Undo restores only those fields, so unrelated edits and background syncs no longer block
  it; it refuses with a message naming the row if the same fields were edited afterwards.
- **Batch edits in Spreadsheets.** Bulk set-category (including clearing back to
  Uncategorised) and bulk delete are one request and one snapshot each, all or nothing.
- **Due dates.** A day-of-month due earlier than the occurrence's own day falls in the
  following month (documented in BACKEND). A due day outside 1-31 is treated as unreadable.
- **Pending feed rows.** Rows you tagged, noted, ruled, linked to a review or transfer, or
  that match a bill you marked paid (same amount, within five days) are never dropped when
  a feed stops returning them; a protected row whose bank re-issues it as posted adopts the
  posted identity instead of doubling. The sync summary reports how many pending rows were
  settled or dropped.
- **UI/UX pass.** Long names and huge amounts truncate with a full-value tooltip instead of
  overflowing; the confirm dialog takes focus and closes on Escape; popouts and menus
  return focus to their opener; inputs have a visible focus ring; dim and placeholder text
  meet 4.5:1 contrast; the SQL console wraps at narrow widths and no longer traps Tab
  (Ctrl+] indents); arrow keys no longer move tiles outside edit mode; Settings controls
  are named.

- **Bug-fix sweep.** A review reproduced 76 defects; most are fixed (see Known issues). API request bodies and query
  parameters are validated and return a 4xx with a one-sentence message instead of a 500;
  statement importers handle trailing times and timezones, two-digit and invalid years,
  Unicode minus signs and dashes, and no longer treat a repeated row or reference number as
  a unique transaction id; recurrence, ledger, goal and transfer-detection edge cases are
  corrected; credentials that cannot be decrypted are written back verbatim and an
  unreadable secrets file is kept beside its replacement; layout sync, the desktop
  launcher, the Sheets, Notes and Editor surfaces and the MCP and assistant bridge
  endpoints each received targeted fixes, each with a regression test.
- **`hash_pin` enforces the PIN rule.** The documented one-line PIN command now refuses
  anything but 8–32 digits, the same rule the app's PIN setting applies.
- **Documentation matches the build.** The README hot-reload steps (the launch token is
  never printed and is stripped from the address bar, so it is read from `sessionStorage`), `GRIDFINANCE_DATA_DIR` (it names the folder that contains `data/`), the
  *What the assistant may change* setting, the `/tiles/{hook}` response shape, and BACKEND's
  `--demo` note (only the desktop launcher removes its temp directory on exit), `StoreDocument` (fifteen lists)
  and the tile and hook counts (52 tiles, 53 hooks, with Period summary and Spending
  calendar added to the index). FRONTEND now describes the shipped 248px/64px rail, drops
  the unimplemented `Ctrl+\` shortcut, drag-to-reorder and `Backspace` row deletion.

- **Verification round.** Fixes found by running the real code paths:
  - *Frameless window resizing never worked.* The WebView2 child window owns the mouse over
    the whole client area, so the system sizing loop ignored drags from the edge strips.
    The page now drives edge resizing through `bounds()` / `resize_to()`, clamped to the
    1024x640 minimum, the same way it drives the titlebar drag (which now also converts CSS
    to physical pixels). The WebView2-missing dialog now names the download page.
  - *AI client limits vanished with the newest SDKs.* `openai` 3.x and `anthropic` 2.x use
    `httpx2`; with `import httpx` failing, the 60 s timeout, the retry limit and the
    no-redirect client were silently dropped. Either library is now found, and a test
    asserts the real client objects carry the timeout, retry limit, base URL and
    `follow_redirects=False` (it is skipped when the SDKs are not installed).
  - *Spent and Gained ignored the canvas period.* A tile without its own period used today's
    month instead of the canvas's, so paging a canvas back left them on the current month;
    `/tiles/{hook}` with an `anchor` had the same fault.
  - *A tile added from Add widget showed a spinner* until the next refresh; it now loads
    straight away.
  - *Viewing a fresh store writes nothing:* tests cover the dashboard tiles and the Notepad
    (its blank first tab is only saved once edited), and the "View rules" popout shows the
    active-rule count as a plain number, not money.

- **Dashboard and chat fixes.** The Hero P&L now uses the reconciled actual net when no
  plan exists, and labels planned versus actual figures and the per-account breakdown.
  The AI chat tile wraps its controls cleanly, scrolls its suggestion chips, no longer
  line-clamps messages, folds tool rounds into one named summary, exposes an *Open full
  chat* control, and stores a visible fallback when a model returns no final text.
- **Manual bill entry.** A new **Add bill** action in the canvas header, canvas menu and
  command palette opens a plan-item form (expense monthly by default); empty plan tiles
  and the bills calendar link to it. Bills are defined as plan items and appear in the
  ledgers, Due soon and Bills calendar.
- **Release builds are unsigned rather than self-signed.** `scripts/build_windows.ps1` no
  longer signs with a self-signed development certificate by default: without a CA-issued
  certificate it builds an unsigned installer, and signing with a certificate that does not
  validate as trusted now fails the build unless `-AllowSelfSigned` is passed for local
  testing. An untrusted signature is treated as invalid by Windows and browsers, adding
  warning signals instead of removing them. Published installers remain self-signed until
  the next release is built with a trusted certificate.

- **Counts read correctly** ("1 transaction", "1 recent change") across tiles, audit
  entries and messages.
- **An absurd goal target says so.** A projection beyond 100 years reads "more than 100
  years away at this pace" instead of a date-range error, and a target above 1e12 is refused.
- **Discard prompt.** Escape, an outside click or closing an editor with unsaved edits asks
  first; a clean popout closes at once.
- **Toasts** have a dismiss button, pause on hover and focus, and announce errors as alerts.

### Known issues in 0.4.0

- The Windows installer in this release is unsigned (no trusted certificate yet), so
  SmartScreen warns on first run.
- Window drag and edge resize were verified at 100% display scaling only; higher scaling
  and mixed-DPI monitors are untested.
- Real AI providers, Redbark and Google Sheets were tested against local fakes only.
- A pending bank row can only be matched to a bill you marked paid by amount and date;
  reconciliation stores no transaction link.
- Account type is not checked against a fixed list, and unknown keys sent to the settings
  endpoint are silently ignored.
- Some tiles are cut off at very small heights, and the Spreadsheets grid has weak keyboard
  and screen-reader support.
- Unsaved edits are not guarded when the whole window is closed or reloaded.
- The light theme tokens exist but nothing selects them.

## 0.3.4 — 2026-12-14

- **A store written before a field existed no longer fails on its first save.** The schema
  upgrade walked the entity tables but not `canvases`, which is kept apart because it
  carries an extra `position` column. A database written before `Canvas.updated_at` existed
  therefore never gained the column, and the app crashed on launch with
  `table canvases has no column named updated_at`. Both the detection and the upgrade now
  go through one `entity_tables()` helper, so a table cannot be invisible to a migration
  again. An existing store upgrades itself on the next launch, after a pre-migration
  snapshot into `data/backups/`.
- **Smaller installers.** Both PyInstaller specs stop copying the provider SDKs a second
  time as `.py` data files and exclude code the app never reaches: pdfplumber's Pillow and
  PDFium renderer, the MCP CLI/client-auth helpers, uvicorn, jsonschema, python-multipart
  and setuptools. The Windows app drops from 103 MB to 60 MB, and the installer from 43 MB
  to 31 MB; `cryptography`, starlette and sse-starlette stay because MCP 2 imports them
  even for a stdio server. A build-only self-test runs the trimmed analysis, parses a PDF
  and lists all 28 MCP tools.
- **Stable installer names.** The release assets are now `GridFinance-setup.exe` and
  `GridFinance-macos-<arch>.dmg`, so the website can link to
  `releases/latest/download/<name>` and always serve the newest build.

## 0.3.3 — 2026-12-14

- **macOS app and installer.** `scripts/build_macos.sh` builds a self-contained
  `GridFinance.app` (Python, the frontend, PDF import, the AI SDKs and the MCP SDK) and a
  drag-to-Applications DMG, ad-hoc signed by default or Developer-ID signed and notarised
  when `MACOS_SIGN_IDENTITY` / `MACOS_NOTARY_PROFILE` are set. A frozen macOS build keeps
  its data in `~/Library/Application Support/GridFinance`, not inside the bundle, and
  stores credentials in the login Keychain. `.github/workflows/macos.yml` runs the backend
  suite on macOS and builds the DMG. The packaged window uses WKWebView on macOS and
  WebView2 on Windows.
- **Layout sync over Tailscale.** Settings → Devices syncs canvases — tile positions,
  sizes, per-tile configuration — between devices on the same tailnet. The listener binds
  only the device's Tailscale address, requires a shared key stored encrypted, and has no
  ledger route. Merge is per canvas and deletion-aware: the newer edit wins, a deletion
  wins a tie, the last canvas is never removed, and canvas order stays local.
- **Desktop redesign.** The production frontend now uses the Programs · Desktop design
  system: a rail, topbar, compact view head, tabular figures and the tile canvas. The
  packaged app runs it in a native WebView2 window rather than opening the default
  browser. The old frontend is preserved in `Frontend v1/`.
- **Frameless window.** The desktop window has no system titlebar. Minimise, maximise and
  close sit in the topbar, which also drags the window; the edges resize it, and maximise
  stops at the taskbar rather than covering it.
- **Google Sheets feed.** Settings → Feeds can poll a link-shared Google Sheet — Redbark's
  Saver destination — while the app is open, hashing the CSV so an unchanged sheet imports
  nothing. New rows go through the same account, currency and dedupe pipeline as the API.
  The link is the credential, so the UI warns that anyone with the link can read the sheet.
  Feeds now refresh automatically on the interval instead of waiting for the button.
- **Update checks.** The app asks GitHub for the latest published release shortly after
  launch and hourly, and offers a newer version with a download link and a Later button.
  Settings → About can turn the check off or run it on demand. Nothing is downloaded or
  installed automatically; a push without a published release is not offered.
- **Security hardening.** The web API requires a per-launch token in the URL fragment; the
  PIN is 8–32 digits, salted with PBKDF2, rate-limited and refused when undecryptable; the
  assistant starts read-only with ask-first on; disabled tools are rejected inside
  `execute_tool`; revision reasons and upload names are sanitised; catastrophic regex rules
  are refused; secrets fail closed instead of falling back to plaintext; and the web
  server bounds connections and request lengths.
- **Privacy, terms and notices.** The installer, wheel and sdist ship `PRIVACY.md`,
  `TERMS.md`, `THIRD_PARTY_NOTICES.md` and the full licence texts; About and the Assistant
  explain what leaves the machine and that the app is not financial advice.

## 0.3.2 — 2026-12-07

- **Windows app and installer.** `scripts/build_windows.ps1` builds a self-contained
  PyInstaller app (Python, the frontend, PDF import, the AI SDKs and the MCP SDK) and an
  Inno Setup per-user installer with a Start Menu shortcut. Data lives beside the
  executable and survives uninstall. Both files are Authenticode-signed; with no
  certificate the build uses a self-signed development certificate (not trusted by
  Windows on another machine), and `-Pfx` accepts a CA-issued certificate.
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
