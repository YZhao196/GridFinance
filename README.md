# GridFinance

[![CI](https://github.com/YZhao196/GridFinance/actions/workflows/ci.yml/badge.svg)](https://github.com/YZhao196/GridFinance/actions/workflows/ci.yml)

A local-first personal budgeting app: a recurring plan, a reconciled ledger, and the
dashboard that reads them. **Version 0.3.2 (beta); Windows.**

**Run it:** `python -m finance_tool.webapp` opens the app in your browser (loopback only,
no Node needed). Add `--demo` for a throwaway copy of the demo data. The frontend is
Preact + TypeScript in `frontend/`; `cd frontend && npm install && npm run build` writes
it into `finance_tool/static/`, and `npm run dev` serves it with hot reload against a
running backend.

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
- **Windows** for credential encryption (DPAPI). On another platform, secrets are stored
  with a `plain:` prefix for development and are not protected.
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
shortcut, keeps `data\` beside the executable, and its uninstaller removes only the program
— your ledger and keys stay. Signed by default with a development certificate; see
[Signing](#signing) for what Windows will and will not trust.

### Signing

The build signs `GridFinance.exe` and the installer with Authenticode. With no certificate
it creates a self-signed development certificate under `build\win\signing\` (git-ignored):
the signature is real, but Windows on any other machine does not trust the root and
SmartScreen still warns.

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

## Test

```powershell
python -m pytest
```

The suite is Qt-free and needs no display. It currently runs 1,208 tests in under a minute.
CI (`.github/workflows/ci.yml`) runs it on Windows, then the frontend tests and build, and
finally checks that the built frontend is committed and that a wheel ships a runnable app.

## Where data lives

Everything is under `data/`: beside the checkout when run from source, beside the
executable in the built app, and in `%LOCALAPPDATA%\GridFinance\data` (or the platform
equivalent) when installed from a wheel — never inside `site-packages`, which an upgrade
owns.

```
data/
  store.db                 the whole domain, in SQLite
  secrets.json             DPAPI-encrypted credentials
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
local tool. **Without a PIN it serves unauthenticated on loopback** — fine for a quick local
read, not for a shared machine.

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

Authenticate with `Authorization: Bearer <PIN>` or `X-PIN: <PIN>`.

```powershell
curl.exe -s -H "X-PIN: 1234" http://127.0.0.1:8765/context
```

```powershell
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-PIN: 1234" -d '{"message":"How much did I spend on groceries last month?"}' http://127.0.0.1:8765/ask
```

`/ask` uses the assistant's configured provider and its own tools; anything it writes is
still gated by **Allow ledger edits** and recorded in the audit log. The API cannot elevate
that. Questions and replies are saved in the assistant transcript, so an external assistant
can hold a follow-up conversation and the user can see what was asked. Set a PIN before starting either PIN-gated surface (avoid leaving it in shell history):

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
- **Statement data and keys stay on this machine**, except for requests you explicitly
  configure: the feed provider you choose, and the LLM provider you choose. Nothing else
  is uploaded.
- **Keys are DPAPI-encrypted** and never written to settings, exports or logs. A key copied
  from another Windows account reads as absent.
- **The assistant can write only when allowed.** `Settings.ai_writes` gates every mutating
  tool, and a `before-ai` revision is taken before the first write.
- **The HTTP API never writes** and binds to loopback only.

## License

Proprietary. Copyright © 2026 Yong Zhao. All rights reserved. This repository is not
licensed for copying, modification or redistribution; no rights are granted by its
publication.
