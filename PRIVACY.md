# Privacy

_Last updated: 13 December 2026 · applies to GridFinance 0.4.0_

GridFinance is a local-first desktop budgeting tool. It does not operate a server, an
account system, analytics or telemetry. The developer receives no ledger, statement or
usage data from your copy of the app.

## What is stored, and where

Everything the app stores lives in its `data/` folder:

- `store.db` — accounts, transactions, plan items, categorisations, notes and settings.
- `statements/` — the statement files you import, and files already read.
- `files/` — the documents you keep and the files you attach in the chat, as ordinary,
  unencrypted files. A file you only attached is removed when the chat is cleared.
- `exports/` and `profile.md` — generated summaries and the assistant's profile notes.
- `secrets.json` — API keys and the PIN hash, encrypted with Windows DPAPI on Windows; on
  macOS the values themselves live in the login Keychain and the file holds only markers.
- `backups/` — revision snapshots taken before migrations, restores and assistant writes.

The folder is beside the executable in the Windows app, beside the repository when run
from source, and in `%LOCALAPPDATA%\GridFinance\data` or
`~/Library/Application Support/GridFinance/data` for an installed wheel or the macOS app.
The About panel shows the exact path. If that path is inside OneDrive, Dropbox or Google
Drive, the app warns you: that service may upload the database, statements and exports.

**The ledger is not encrypted at rest.** `store.db`, `statements/`, `exports/` and
`profile.md` are ordinary files that anything running as you — or anyone with the disk —
can read. Only `secrets.json` (API keys and the PIN hash) is encrypted. If the device may
be lost, stolen or shared, turn on the operating system's full-disk encryption: BitLocker
on Windows, FileVault on macOS, or LUKS on Linux. Keep the data folder out of shared or
cloud-synced locations when the ledger is sensitive; the app warns but does not move it.

## The desktop window

GridFinance renders its interface in a native window using Microsoft Edge WebView2. The
web engine is a Microsoft component and Microsoft's terms and privacy statement apply to
it; GridFinance does not enable web analytics or remote content. The UI and API are served
from loopback on this computer. The app's per-launch token is handed directly to the window
and kept in the window's session only; it is not written to the log or printed. The launch
log records the port and data folder, never the token.

## External AI providers

The assistant only contacts a provider you configure. With **Ollama** selected, requests
stay on the machine running Ollama. With Anthropic, OpenAI, DeepSeek, OpenRouter or a
custom OpenAI-compatible endpoint, the request leaves this computer and is handled under
that provider's terms and privacy policy.

A request can include:

- account names, balances and the currency;
- recent income, spending, net figures and category totals;
- the merchant and description of transactions the assistant searches;
- rows returned by the assistant's read-only SQL queries;
- the conversation text and the assistant profile notes;
- the names, categories, dates and notes of your documents when the assistant lists them;
- **the whole contents of any file you attach**, sent again with each later message until you
  start a new chat.

The API key is sent to that provider as an authentication header. It is never included in
exports or logs. The assistant panel repeats this disclosure before you configure a
provider.

## Redbark and bank feeds

If you enable bank sync, the app sends your Redbark API key to `api.redbark.com` and
receives accounts and transactions from it. Redbark is a separate third-party Consumer
Data Right data intermediary; its own privacy policy, consent flow and security terms
apply to that exchange. GridFinance never receives or stores your internet-banking
password and cannot move money.

If you use the Google Sheets feed, the app fetches the sheet from `docs.google.com` on the
refresh interval while it is open. Google sees those requests and hosts the sheet. The
sheet must be shared as "anyone with the link (Viewer)", so anyone who obtains the link can
read every transaction in it; GridFinance stores no Google credentials. Use a dedicated
transactions-only sheet, do not post the link, and stop sharing it when you stop using the
feed.

## Update checks

Unless you turn it off, the app asks `api.github.com` for this repository's latest
published release shortly after launch and hourly while it is open. The request carries no
account or ledger data — GitHub sees the connection metadata it would see for any request,
including your IP address. The check never downloads or installs anything; a newer release
is offered as a link to its release page. Turn it off with **Check for updates
automatically** in Settings → About, which also has a manual **Check now**.

## What the app does not do

- No analytics, crash reporting, advertising or telemetry.
- No account registration and no developer-operated cloud.
- No sale or sharing of personal information by the developer (the developer has none).
- No collection from children.

## Your controls

- **See the data:** Settings → About shows the data directory; files are ordinary local
  files.
- **Export:** Settings → Data exports the ledger as JSON and summaries as files.
- **Delete:** close the app and delete its `data/` folder. Delete individual statements
  through the import history or the folder, and documents on the Documents page. Backups
  hold the list of documents, not the files themselves, so copy `files/` to keep them.
- **Credentials:** remove individual keys in Settings → Assistant / Feeds / Security, or
  use **Clear all secrets**.
- **Network:** leave the AI provider empty and bank sync off to keep the app entirely
  local; block outbound traffic for the executable if you want a hard guarantee.
- **PIN and bridges:** the assistant and read APIs only run when you start them, require a
  PIN, and lock after repeated failures.
- **Inbox:** files dropped into `statements/inbox` are listed but not imported until you
  approve them (Scan now in Settings or the Import panel). Automatic import is off by
  default; turn it on only if you trust everything that can write to that folder.
- **Profile:** if `profile.md` changes outside the app, the assistant ignores it until you
  open it in Settings → Assistant → Edit profile and save (approve) it.

## Security

On Windows, API keys and the PIN hash are encrypted with DPAPI under your Windows account;
copying `secrets.json` to another account leaves it undecryptable. On macOS they live in
the login Keychain, protected by the OS account. The PIN is salted and hashed with PBKDF2.
The web UI is only usable from the launch URL, which carries a per-launch token. On Linux
development installs, secrets use a clearly marked `plain:` fallback because no platform
key store is bound; do not use that mode for real credentials.

**Layout sync** is off by default. When you turn it on, this device listens on its own
Tailscale address and exchanges canvas layouts — canvas names, tile ids, positions, sizes
and per-tile configuration — with the devices you pair using the shared key. No
transaction, account, statement, note, chat message or credential is included in a layout
bundle. Tailscale itself encrypts the connection between devices; the app additionally
requires the sync key. Turning layout sync off stops the listener.

The optional assistant and read bridges serve only on loopback and protect requests with
the PIN. That PIN crosses loopback as an ordinary HTTP header with no TLS challenge: the
transport is accepted as local-only, and sniffing it requires code already running on this
machine with elevated access. Keep the bridges on loopback, use a PIN you do not reuse
elsewhere, and stop a bridge when you are not using it.

Back up `data/` if you care about the ledger. The developer cannot recover a lost,
corrupted or encrypted-away data folder.

## Australian Privacy Act and GDPR

The developer does not collect personal information through the app. If you use an
external AI provider or Redbark, those organisations process the request under their own
privacy policies and may transfer data outside Australia. If you distribute GridFinance
to other people, you are responsible for the notices and consents that apply to your
distribution. This document describes the app's behaviour; it is not legal advice.

## Contact

Privacy questions: open an issue at <https://github.com/YZhao196/GridFinance>.
