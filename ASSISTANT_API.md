# Connecting a personal assistant

GridFinance offers two local integration surfaces:

- **MCP over stdio** — for Claude Desktop, Claude Code, or any MCP client.
- **A loopback JSON API** — for an assistant that speaks HTTP.

Both read the same `data/` directory, both can ask the in-app finance assistant a question,
and neither can elevate a write: `Settings.ai_writes`, the `before-ai` revision and the
audit log apply exactly as they do in the app.

## Prerequisites

- A GridFinance store at `data/` (the folder this checkout uses by default).
- A **PIN** (8–32 digits) set in `secrets.json`, because the HTTP bridge requires one. The command refuses any other PIN. Set it with:

```powershell
python -c "from finance_tool.httpapi import hash_pin; from finance_tool.store.secrets import load_secrets, save_secrets; s = load_secrets(); s.app_pin_hash = hash_pin(input('PIN: ')); save_secrets(s)"
```

- For `/ask` and `ask_finance_assistant`: a configured provider, model and key (or a local
  Ollama endpoint; Anthropic, OpenAI, DeepSeek, OpenRouter and a custom OpenAI-compatible
  endpoint all work), plus the `ai` extra.
- For MCP: the `mcp` extra.

## MCP

Run it from the same folder as the app or a checkout:

```powershell
python -m finance_tool.mcp_server
```

Claude Desktop configuration (adjust the path and interpreter):

```json
{
  "mcpServers": {
    "gridfinance": {
      "command": "python",
      "args": ["-m", "finance_tool.mcp_server"],
      "cwd": "D:\\path\\to\\Finance Tool"
    }
  }
}
```

### What it exposes

**Read**

`get_finance_context`, `search_transactions`, `get_spending_summary`,
`list_uncategorised`, `list_review_items`, `list_categories`, `list_recurring`,
`upcoming_expenses`, `late_payments`, `list_notes`, `read_note`, `list_audit`,
`read_tile`, `query_sql`, `list_custom_tiles`, `run_custom_tile`, `read_profile`,
`list_documents` (names, categories and dates; never a file's contents).

**Write** (gated by `Settings.ai_writes`, audited)

`set_category`, `create_rule`, `add_note`, `append_to_profile`, `write_summaries`,
`create_note`, `append_to_note`, `add_expense`, `settle_bill`, `create_custom_tile`,
`save_goal`, `update_bill`, `save_document`.

`late_payments` lists overdue plan expenses with candidate bank rows that may have settled
them; `settle_bill` marks one occurrence paid or unpaid, moves its due date, or skips it, so
a payment that lands late can be reconciled without touching the rest of the series.

**Delegate**

`ask_finance_assistant(message, context="")` — sends the question to the in-app assistant
and returns its reply and tools used. This is not in the finance model's own tool list, so
the assistant cannot call itself.

**Resources**

`finance://context`, `finance://accounts`.

## HTTP bridge

```powershell
python -m finance_tool.assistant_api
```

It binds to `127.0.0.1:8765`, requires the PIN, and refuses to start if none is set.
Options: `--data-dir`, `--port`, `--host` (loopback only).

### Authentication

Send `Authorization: Bearer <PIN>` or `X-PIN: <PIN>`. `/health` is open; everything else
returns `401` without the right PIN and `503` if no PIN is configured.

### Endpoints

| Method and path | Body | Returns |
|---|---|---|
| `GET /health` | — | `{"status":"ok"}` |
| `GET /context` | — | `{"context": "Accounts: …"}` |
| `GET /hooks` | — | `{"hooks": […], "account_scoped": […]}` |
| `GET /models` | — | Provider, model, configured flag, and the models that provider reports |
| `GET /tiles/{hook}?lens=month&anchor=2026-11-01&account=a_1&include_transfers=true` | — | `{"hook": …, "period": [start, end], "data": {"value", "delta", "sign", "note", "series", "rows", "extra"}}`; `data` is `null` when the tile has nothing to show |
| `POST /query` | `{"sql":"SELECT …","limit":200}` | `{"columns": […], "rows": […], "count": N}` |
| `POST /ask` | `{"message":"…","context":"…"}` | `{"ok":true,"reply":"…","tools_used": […]}` |

Examples:

```powershell
curl.exe -s -H "X-PIN: <your PIN>" http://127.0.0.1:8765/context
```

```powershell
curl.exe -s -H "X-PIN: <your PIN>" "http://127.0.0.1:8765/tiles/period_summary?lens=month&anchor=2026-11-15"
```

```powershell
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-PIN: <your PIN>" -d '{"sql":"SELECT category, round(sum(amount),2) AS total FROM transactions WHERE amount < 0 GROUP BY category ORDER BY total LIMIT 10"}' http://127.0.0.1:8765/query
```

```powershell
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-PIN: <your PIN>" -d '{"message":"How much did I spend on groceries last month?","context":"Canvas: Dashboard"}' http://127.0.0.1:8765/ask
```

### Errors

| Status | Meaning |
|---|---|
| `400` | The body is not JSON, a required field is empty, or the SQL was refused |
| `401` | Missing or wrong PIN |
| `429` | Too many wrong PINs; wait for the lock to expire |
| `404` | Unknown route or hook id |
| `413` | Body over 1 MB, or message over 8,000 characters |
| `502` | The provider call failed; the message says why |
| `503` | No store, no PIN configured, or no AI provider configured |

Errors are `{"error":"…"}`. They are sentences meant to be shown, not stack traces.

### Limits

- Body: 1 MB.
- Message: 8,000 characters.
- SQL: one `SELECT`/`WITH`, limit clamped by `query.run_query` (5,000); a statement
  running longer than 3 seconds is stopped with a 400.
- Writes while the desktop app is open: the app reloads on its next save and asks you to
  repeat that one change; changes queued by MCP then appear. Closing the app first avoids it.
- Store: opened read-only for reads; `/ask` opens it writable so the transcript and any
  allowed tool write can be saved.

## Security

- Loopback only. The bridge refuses a non-loopback host.
- The PIN is mandatory for the bridge. It is 8–32 digits, stored as a salted PBKDF2 hash
  (older SHA-256 hashes still verify until the PIN is changed), and five wrong attempts
  lock the surface for five minutes. The value itself is never stored or returned.
- No secrets leave the process: no endpoint returns a key, and query results come from the
  database, which does not contain them.
- SQL is read-only in SQLite (a `mode=ro` connection plus an authorizer), not just checked
  for keywords.
- `/ask` cannot elevate writes. The finance assistant's *What the assistant may change* setting (`ai_writes`), audit entries
  and `before-ai` revision are the same ones the app uses.
- Questions and replies are persisted in the assistant transcript, so the user can see what
  an external assistant asked.
- Requests are not logged; URLs can name tiles or queries.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `refused to start` / `503 no PIN` | Set the PIN (above) and restart. |
| `503 no AI provider is configured` | Configure provider, model and key in Settings; the response names what is missing. |
| `401 PIN required` | Send the `X-PIN` header or a bearer token. |
| `502` from `/ask` | The provider rejected the call or timed out; the message names the provider error. |
| `404` from `/tiles/…` | Use a hook id from `GET /hooks`. |
| MCP tools missing | The server needs the `mcp` extra, and `/ask` needs the `ai` extra and a configured provider. |
| `503` / “Could not reach …” | Check that the provider is reachable and the base URL/key are right; `GET /models` lists what that provider reports. |
| Ollama model supports no tools | Choose a tool-capable model; classification still works on models without tools. |
