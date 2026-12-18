# GridFinance

[![CI](https://github.com/YZhao196/GridFinance/actions/workflows/ci.yml/badge.svg)](https://github.com/YZhao196/GridFinance/actions/workflows/ci.yml)

A local-first personal budgeting app: a recurring plan, a reconciled ledger, and the
dashboard that reads them. **Version 0.3.4 (beta); Windows and macOS.**

**Run it:** the packaged app opens a native window — WebView2 on Windows, WKWebView on
macOS — and GridFinance is a desktop program, not a website. `scripts/desktop.py` starts
the loopback API and embeds the built frontend in that window; closing it stops the
server. The window is frameless: the topbar carries minimise, maximise and close, drags
the window, and the edges resize it on Windows. Add `--demo` for a throwaway copy of the
demo data.

For development only, `python -m finance_tool.webapp` serves the same app at a loopback URL
and opens your browser. The frontend is Preact + TypeScript in `frontend/`;
`cd frontend && npm install && npm run build` writes it into `finance_tool/static/`.

For hot reload, run the backend (port 8000, the default Vite proxies to) and Vite
(`cd frontend && npm run dev`) separately. The backend never prints the launch token, and
the app removes `#token=…` from the address bar as soon as it has read it, so start the
backend without `--no-browser`, open DevTools on the tab it opens, run
`sessionStorage.getItem("gridfinance.token")`, and put the result on the Vite URL, e.g.
`http://localhost:5173/#token=<that value>`. The token is kept in that tab only. A window
opened without it is refused with “not authorised”.

- `CHANGELOG.md` — the release history.
- `BACKEND.md` — the contract: store, engine, hooks, the AI features and the integration
  surfaces.
- `FRONTEND.md` — the specification the frontend was built from: every surface, component,
  state and acceptance criterion.
- `ASSISTANT_API.md` — connecting an external personal assistant over MCP or HTTP.
- `design-doc.md` — the product specification both derive from.

## Screenshots

![The dashboard: P&L, due soon, spent, ledgers, goals and the bills calendar](docs/screenshots/dashboard.jpg)

| Add a widget | Spreadsheets |
|---|---|
| ![The add-widget gallery with live tile previews](docs/screenshots/add-widget.jpg) | ![The spreadsheet view with filters and Excel export](docs/screenshots/spreadsheets.jpg) |

## Requirements

- **Python 3.11 or newer** (3.11, 3.12 and 3.13 are tested).
- **Windows 10/11 or macOS 12 or newer** for the desktop app. The Windows window uses
  Microsoft Edge WebView2 (included with Windows 11; Windows 10 needs the Evergreen
  runtime); macOS uses the system WebKit. Credentials are encrypted with DPAPI on Windows
  and the login Keychain on macOS. On other platforms, secrets use a clearly marked
  `plain:` development fallback and are not protected; do not use it for real API keys.
- The core has **no third-party dependencies**. Optional extras add PDF parsing, the LLM
  SDKs and the MCP server.

## Install

```powershell
python -m pip install -e .
```

or, with every optional feature:

```powershell
python -m pip install -e ".[all]"
```

| Extra | Adds | Without it |
|---|---|---|
| `ingest` | `pdfplumber` | CSV, OFX and CAMT.053 still import; a PDF reports the missing extra |
| `ai` | `anthropic`, `openai` | no assistant or LLM categorisation; the reason is shown |
| `mcp` | `mcp` | the MCP server does not start; everything else works |
| `desktop` | `pywebview` | the native window entry point is unavailable; the browser dev run still works |
| `dev` | `pytest` | — |

## Windows app and installer

`scripts/build_windows.ps1` produces a self-contained app and a per-user installer:

```powershell
scoop bucket add extras
scoop install extras/inno-setup osslsigncode
.\scripts\build_windows.ps1
```

Outputs are `dist\GridFinance\` (the app, Python included), `dist\GridFinance-<version>-setup.exe`
and `dist\SHA256SUMS.txt`. The installer needs no administrator rights, adds a Start Menu
shortcut, opens the app in a native WebView2 window, keeps `data\` beside the executable,
and its uninstaller removes only the program — your ledger and keys stay. It also installs
`PRIVACY.md`, `TERMS.md`, `THIRD_PARTY_NOTICES.md` and the `licenses/` folder. The bundle
is about 62 MB: SDK modules ship once in the PYZ, and the unused PDF renderer and MCP HTTP
extras are excluded.

With no certificate the build produces an unsigned installer; see
[Signing](#signing) for what Windows will and will not trust.

## macOS app and installer

`scripts/build_macos.sh` produces `dist/GridFinance.app` and a drag-to-Applications DMG:

```bash
./scripts/build_macos.sh
```

The build needs macOS 12+, Xcode command-line tools, Python 3.11+ and Node (unless the
committed frontend is used). It creates a build virtualenv, installs `.[all]` plus
PyInstaller and Pillow, renders the `.icns`, builds the bundle and wraps it in
`dist/GridFinance-macos-<arch>.dmg` with an Applications shortcut. The app keeps
its data in `~/Library/Application Support/GridFinance`, not inside the bundle, so
replacing the app on the next install leaves the ledger alone. It uses the same trimmed
bundle as Windows, plus the pyobjc frameworks WebKit needs.

With no certificate the bundle is signed ad-hoc: it runs on the Mac that built it and on
other Macs only after the usual Gatekeeper quarantine override. For distribution, set a
Developer ID and, optionally, notarisation credentials:

```bash
MACOS_SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
  MACOS_NOTARY_PROFILE="gridfinance" ./scripts/build_macos.sh
```

`MACOS_NOTARY_PROFILE` names a `notarytool` keychain profile created with
`xcrun notarytool store-credentials`. The build signs with the hardened runtime, submits
the DMG, staples the ticket and writes `dist/SHA256SUMS-macos.txt`. CI
(`.github/workflows/macos.yml`) builds the DMG on every pull request and attaches it to a
tagged release.

### Signing

The build signs `GridFinance.exe` and the installer with Authenticode only when given a
certificate. With no certificate it builds an unsigned installer. `-AllowSelfSigned` creates
a self-signed development certificate under `build\win\signing\` (git-ignored) for testing the
signing path, but Windows on another machine does not trust the root and treats the signature
as invalid; the build rejects any signature that does not validate unless that switch is
passed, and those builds must not be published.

For a trusted signature, pass a CA-issued code-signing certificate:

```powershell
.\scripts\build_windows.ps1 -Pfx C:\certs\gridfinance.pfx -PfxPassword $env:GRIDFINANCE_PFX_PASSWORD
```

What is available in 2026:

- **OV code-signing certificate** (individual or organisation). Since 2023 the private key
  must live on a hardware token or in a cloud HSM, so pick a provider that supports cloud
  signing or a token. Certum and SSL.com issue to individuals; expect roughly
  US$100–200/year for cloud/OV plans. Ranges vary; check current pricing.
- **EV** certificates no longer bypass SmartScreen either — both OV and EV build reputation
  from downloads. EV is only worth it for drivers/procurement.
- **Azure Trusted Signing (Microsoft Artifact Signing)** does public-trust signing for
  organisations in Australia (registered business required, ~US$10/month plus Azure
  subscription); individuals are limited to the US and Canada.
- **Microsoft Store (MSIX)** signs the package for you, but means store packaging and review.

Expect SmartScreen to warn until a trusted certificate is used *and* the download has some
reputation; signing removes “Unknown publisher”, not every warning on day one.

## Updates

The app checks GitHub for the latest published release shortly after launch and hourly
while it is open. When a newer version exists it shows a banner with a **Download** link
to the release page and a **Later** button; Settings → About turns the check off and has a
manual **Check now**. Nothing is downloaded or installed automatically.

Only a published Release is offered, so publishing one is the release step: tag it, update
`__version__`, attach `GridFinance-<version>-setup.exe`,
`GridFinance-macos-<arch>.dmg` and the checksum files, and older builds will offer it. A
push to `main` alone is not an installable update and is deliberately not offered. The DMG
name is stable (`releases/latest/download/GridFinance-macos-<arch>.dmg`), so the site and
the in-app link do not need to know the version.

## Sync layouts with Tailscale

Settings → **Devices** syncs canvas layouts between your own devices over
[Tailscale](https://tailscale.com/download). Only the layout moves: canvas names, tile
ids, positions, sizes and per-tile configuration such as the account filter. The ledger,
statements, notes, AI keys and credentials never leave the computer that holds them.

1. Install Tailscale on each device and sign in to the same tailnet.
2. On the first device, turn on **Sync layouts on this tailnet**, then copy the key from
   **Show key**. The panel shows the address it listens on (`100.x.y.z:8767`).
3. On the second device, paste that key under **Use another device's key** and turn sync
   on. Both devices now share the key.
4. **Sync with every device** merges with every online GridFinance peer; a device's
   **Sync** button syncs with that one.

The listener binds only the device's own Tailscale address (or loopback for a single
machine), so it is not reachable from the local network or the internet, and every
request must carry the shared key. Merge is per canvas: the newer edit wins, and a canvas
deleted on one device is not restored by a peer that still had it. Canvas *order* stays
local to each device. Turning sync off stops the listener; the key stays encrypted on
disk until you rotate or remove it.

## Test

```powershell
python -m pytest
```

The suite is Qt-free and needs no display. It currently runs 1,328 tests in about a minute.
CI (`.github/workflows/ci.yml`) runs it on Windows, then the frontend tests and build, and
finally checks that the built frontend is committed and that a wheel ships a runnable app.
`.github/workflows/macos.yml` runs the same backend suite on macOS and builds the DMG.

## Where data lives

Everything is under `data/`: beside the checkout when run from source, beside the Windows
executable in the built app, and in the user data folder when installed from a wheel or
built as a macOS app — `%LOCALAPPDATA%\GridFinance` on Windows and
`~/Library/Application Support/GridFinance` on macOS, which the app owns; never inside
`site-packages` or an `.app` bundle, which an upgrade replaces. Set `GRIDFINANCE_DATA_DIR`
to choose another root: the variable names the folder that *contains* `data/`, so the
store lands in `<GRIDFINANCE_DATA_DIR>/data/store.db`. To keep using an existing folder
of data, point the variable at its parent.

When the data folder sits inside OneDrive, Dropbox or Google Drive, Settings → About warns
you: the sync service may upload the database, statements and exports. Installed builds
live outside those folders and are not synced.

```
data/
  store.db                 the whole domain, in SQLite
  secrets.json             credentials encrypted with DPAPI or the macOS Keychain
  backups/                 snapshots, including pre-migration copies
  statements/inbox/        drop statement files here
  statements/processed/    files already read
  exports/FY<year>/        generated markdown summaries
  profile.md               assistant notes about you
```

`store.db` and `secrets.json` belong together: copying the database to another machine
leaves the encrypted keys undecryptable, and the app reports them as unconfigured rather
than failing.

## Importing statements

Supported now: CSV, OFX, CAMT.053 and ANZ-style PDF (the last needs the `ingest` extra).
Drop files into `data/statements/inbox/` and scan:

```powershell
python -c "from finance_tool.store.store import Store; from finance_tool.engine.intake import scan_inbox; from finance_tool import paths; s = Store.load(paths.DATA_DIR); print([o.describe() for o in scan_inbox(s)]); s.close()"
```

Files are moved to `processed/` only after the store has been saved, and one statement is
one record in the import history even when it failed. Re-importing the same file imports
nothing. A statement that does not name its account is placed by masked number or unique
name, and refused if the answer is ambiguous.

## Models: external BYOK or local Ollama

The assistant works with an external provider and your own API key, or with a local Ollama
server. Settings → Assistant offers **Anthropic**, **OpenAI**, **DeepSeek**, **OpenRouter**,
**Custom (OpenAI-compatible)** and **Ollama (local)**. For any of them, *List models* reads
the provider's catalogue with your saved key (Ollama reads its local `/api/tags`); a custom
endpoint needs its base URL and key first. Keys are encrypted at rest and only sent to the
provider you chose.

A custom endpoint is any OpenAI-compatible gateway — Groq, Together, vLLM, LM Studio, a
company proxy. Set the base URL (for example `https://api.groq.com/openai/v1`), paste the
key and pick a model from *List models* or type it.

**What leaves the machine.** With an external provider, requests include account names
and balances, recent income and spending, categories, merchants and any ledger rows the
assistant reads. Ollama keeps requests local. Provider privacy terms apply. AI output can
be wrong; GridFinance is not financial advice. The full data flow is in
[PRIVACY.md](PRIVACY.md).

### Local models with Ollama

Ollama is a first-class provider: no key, no cloud call. Install Ollama, pull a
tool-capable model, then point GridFinance at it:

```powershell
ollama pull llama3.1
```

```powershell
python -c "from finance_tool.store.store import Store; s = Store.load(); s.settings.ai_provider = 'ollama'; s.settings.ai_model = 'llama3.1'; s.settings.ai_base_url = 'http://localhost:11434'; s.save(); s.close()"
```

A base URL with or without `/v1` is accepted and normalised. Leave the key empty. The same
provider serves chat, classification, the AI tiles, MCP `ask_finance_assistant` and the
assistant API's `/ask` and `/models`.

Models without tool support can still classify, but the assistant's tools need a model that
supports them; the error names the model rather than failing silently.

## Redbark without the API: Google Sheets

Redbark's **Saver** plan (A$10/month) writes transactions to a Google Sheet but does not
include API or webhook access. GridFinance can read that sheet directly:

1. In Redbark, add a **Google Sheets** destination and choose the **Transactions only**
   layout.
2. In Google Drive, share the sheet as **Anyone with the link (Viewer)**.
3. In Settings → Feeds, turn on **Sync from a Google Sheet** and paste the link.

The link is the credential: anyone who obtains it can read the sheet. Use a dedicated
transactions-only sheet, do not post the link, and stop sharing it when you stop using the
feed. The sheet needs Date, Amount and Account columns; Redbark's layout has them.

While the app is open it refreshes on the **Refresh every (minutes)** interval (15 by
default) and once shortly after launch. An unchanged sheet is recognised by hashing the
CSV, so a refresh with nothing new imports nothing. New rows go through the same
account, currency and dedupe pipeline as the API; pending rows follow **Include pending
transactions**. Everything else — importing statements, the assistant — works as before.

## Running the integration surfaces

Three optional surfaces, all reading the same `data/` directory. The full integration guide
— MCP configuration, every endpoint, auth, limits and troubleshooting — is in
[ASSISTANT_API.md](ASSISTANT_API.md).

```powershell
python -m finance_tool.mcp_server
```

MCP over stdio. It exposes the read tools, the allowed writes, `read_tile`, `query_sql`,
custom-tile tools, and **`ask_finance_assistant`** — a call that delegates a question to the
in-app assistant and returns its reply.

```powershell
python -m finance_tool.httpapi
```

The CDR-shaped API on `127.0.0.1:8000`: read-only accounts, balances and transactions for a
local tool. **A PIN is required** — it refuses to start without one, and five wrong
attempts lock it for five minutes.

```powershell
python -m finance_tool.assistant_api
```

The assistant bridge on `127.0.0.1:8765`, for a personal assistant that speaks HTTP rather
than MCP. **A PIN is required** — it refuses to start without one.

| Method and path | Returns |
|---|---|
| `GET /health` | `{"status":"ok"}` |
| `GET /context` | The finance context text the in-app assistant reads |
| `GET /hooks` | Every tile hook id, and which are account-scoped |
| `GET /tiles/{hook}?lens=month&anchor=2026-11-01&account=a_1` | That tile's `WidgetData` |
| `POST /query` `{"sql":"SELECT …","limit":200}` | Columns and rows, read-only |
| `POST /ask` `{"message":"…","context":"…"}` | The finance assistant's reply and tools used |

Authenticate with `Authorization: Bearer <PIN>` or `X-PIN: <PIN>`. PINs are 8–32 digits.

```powershell
curl.exe -s -H "X-PIN: <your PIN>" http://127.0.0.1:8765/context
```

```powershell
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-PIN: <your PIN>" -d '{"message":"How much did I spend on groceries last month?"}' http://127.0.0.1:8765/ask
```

`/ask` uses the assistant's configured provider and its own tools; anything it writes is
still gated by **What the assistant may change** (Settings → Assistant) and recorded in the audit log. The API cannot elevate
that. Questions and replies are saved in the assistant transcript, so an external assistant
can hold a follow-up conversation and the user can see what was asked. Set a PIN before starting either PIN-gated surface (avoid leaving it in shell history).
It must be 8–32 digits; the command refuses anything else:

```powershell
python -c "from finance_tool.httpapi import hash_pin; from finance_tool.store.secrets import load_secrets, save_secrets; s = load_secrets(); s.app_pin_hash = hash_pin(input('PIN: ')); save_secrets(s)"
```

## Migrating from AI Finance Manager

The migration is one-way, read-only on the AFM database, and verified before it reports
success. Start with a dry run:

```powershell
python scripts/migrate_afm.py --afm-db "..\AI Finance Manager\data\finance.db" --data-dir data --dry-run
```

Then run it without `--dry-run`. It refuses a destination that already holds data unless
you pass `--force`; force takes a backup of the database, secrets and profile first. Use
`--allow-live` only if you accept a snapshot of a database AFM still has open.

## Security notes

- **No banking write access.** There is no credential or code path that can move money;
  feeds are read-only and statements are files.
- **The app is local-first, not local-only.** Ledger and statement files stay on this
  machine. The only outbound requests are the ones you configure: Redbark (if bank sync is
  on), Google Sheets (if enabled), the AI provider you choose, and the GitHub update check.
  The update check can be turned off in Settings → About; the web UI, the assistant bridge
  and the read API are loopback-only. Layout sync is the one listener that faces the
  network, and it binds only this device's Tailscale address, carries only canvases, and
  requires the shared sync key.
- **The web API needs a fresh launch token.** The launcher puts a per-launch token in the
  URL fragment; API requests without it are refused, so another local process cannot drive
  the write-capable API just by finding the port.
- **PINs are hardened.** 8–32 digits, salted PBKDF2, five failed attempts → five-minute
  lockout. Both bridges refuse to start without one.
- **Keys are encrypted by the operating system** — DPAPI on Windows, the login Keychain
  on macOS — and never written to settings, exports or logs. A key that cannot be
  decrypted is reported, not treated as absent. On Linux development installs the
  fallback is explicit base64 and should not hold real keys.
- **The assistant is read-only by default.** `ai_writes` starts off and `ai_confirm` starts
  on; a `before-ai` revision is taken before the first write, and every write is audited.
  Disabled tools are rejected inside `execute_tool`, not just hidden from the chat UI.
- **Untrusted text is treated as data.** Transaction descriptions, notes, profiles and
  tool results are framed as untrusted in the system prompt, and regex rules that could
  backtrack catastrophically are refused.
- **The HTTP read API never writes** and binds to loopback only.

## Privacy and legal

- [PRIVACY.md](PRIVACY.md) — what is stored locally, what external providers receive, and
  your controls.
- [TERMS.md](TERMS.md) — the end-user licence, AI and no-financial-advice terms, and
  Australian Consumer Law wording.
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — every bundled component and its
  licence; full texts in [`licenses/`](licenses/).

GridFinance is a budgeting tool, not a financial adviser. Figures, forecasts and AI output
may be wrong; verify before acting.

## License

The compiled application is licensed under [TERMS.md](TERMS.md). The source code is
proprietary: copyright © 2026 Yong Zhao, all rights reserved. This repository is not
licensed for copying, modification or redistribution of its source; no source rights are
granted by its publication. Third-party components remain under the licences listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
