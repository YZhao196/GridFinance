# Backend reference

The Qt-free half of the app: `store/`, `engine/`, `hooks/`, and the packages built over
them for statement ingestion, live feeds, categorisation, the LLM assistant, MCP, the
read-only SQL console, the local HTTP API and the AI Finance Manager migration.

**Status, 2026-12-07: implemented.** The Preact frontend lives in `frontend/` and builds
into `finance_tool/static/`. References below to `ui/`, to `--shot` and to the widget
catalogue describe the *reference frontend that was deleted* — kept because they record
decisions worth reusing,
not because that code is still here.

Written 2026-10-07 against schema v1; §10 records the extensions through schema v6. This
document is the contract a new frontend reads.

Read alongside `design-doc.md`, which is the specification, and `FRONTEND.md`, which is the
interaction spec. This document describes what was *built*: the same decisions, plus the
parts the spec left open, plus the traps that cost time.

**Sizes.** 20.5k lines of backend / 62 files; 15.1k lines of tests. **1,328 tests collected**,
2 skipped (POSIX file-mode and non-Windows path checks that cannot run on Windows). No
`ui/`.

---

## 1. The one law

**The store and the engine import no Qt, at all.** Not "mostly", not "except one helper".
`tests/test_layering.py` enforces it two ways: it imports every module under `store/`,
`engine/` and `hooks/` in a **subprocess with PyQt6 blocked from the import system**, and
it greps the sources for the string `PyQt6`.

Three reasons, in order of how much they cost to lose:

1. **The engine is testable without a display.** Every number is produced by a function
   that takes data and returns data, so the whole backend is exercised in ~11 seconds with
   no window, no event loop and no flakiness. With the frontend removed this is no longer a
   nicety: it is the only way anything is tested.
2. **Screenshots were deterministic.** The reference frontend's `--shot` harness relied on
   there being no animation and no clock inside the engine, so the same store rendered the
   same pixels. A new frontend gets that property for free if it keeps the same rule.
3. **"The ledger says X but the chart says Y" becomes impossible.** There is one place
   each figure comes from, and the UI cannot compute a competing one — it has no access
   to the arithmetic.

Corollaries a frontend must respect:

- A UI file may not import another UI file's internals; shared behaviour moves down a layer.
- The UI reads through `StoreView`, never through `store.doc` directly (except where it is
  deliberately mutating an entity in place, see §4.6).
- No engine function takes a widget, a `QObject`, or a signal.
- No engine function reads the clock. `today` is always a parameter.
- The packages above `engine` — `llm`, `assistant`, `query`, `httpapi`, `mcp_server` — are
  Qt-free too. They are things the backend *offers*, never things the frontend imports a
  screen from.

---

## 2. Package map

```
finance_tool/
  paths.py            where data lives: store.db, secrets.json, backups/, statements/,
                      exports/, profile.md (Application Support in a macOS .app)
  layout_sync.py      canvas-only sync over Tailscale: bundle, merge, listener, client
  demo.py             a small in-memory dataset for --demo and --shot. Never written to disk.
  store/              +--------------------------------------------------+
    entities.py       |  no Qt in this block, enforced by a test          |
    codec.py          |                                                  |
    db.py             |   store  ──▶  engine  ──▶  hooks  ──▶  ui        |
    history.py        |   entities   pure         WidgetData   Qt only   |
    migrations.py     |                                                  |
    secrets.py        |  llm/ assistant/ query/ httpapi/ mcp_server/      |
    store.py          |  sit above engine and below the frontend          |
  engine/             +--------------------------------------------------+
    rrule.py       recurrence.py  periods.py   ledger.py   analytics.py
    goals.py       shared.py      tracker.py   detect.py
    categorise.py  search.py      importers.py sync.py
    statements.py  intake.py      feeds.py     categories.py
    review.py      classify.py    transfers.py exports.py    audit.py
  hooks/
    types.py       HookContext, WidgetData, Row
    scope.py       account and transfer scope applied before a hook runs
    views.py       named views for the tiles that absorbed a merge
    templates.py   ratio, share_of, delta, cumulative, rolling_mean, scale, combine
    cache.py       memoisation keyed on store.version
    library.py     the 53 hooks the catalogue and the bell call
  llm/              provider-neutral chat + classification; lazy SDK imports
  assistant/        chat loop, 31 tools, finance context
  query.py          read-only SQL over the store
  tiles.py          run a saved custom-tile SELECT as WidgetData
  httpapi.py        local CDR-shaped read-only HTTP API, PIN-gated
  assistant_api.py  loopback JSON bridge: context, tiles, SQL, and ask-the-finance-AI
  mcp_server.py     stdio MCP server exposing the tools and delegation
  migrate_afm.py    one-way import of an AI Finance Manager database
  ui/               the only package that imports PyQt6 (currently absent)
```

Dependency direction is one-way and does not cycle:

```
paths ← store ← engine ← hooks ← ui
                 ▲
      llm, assistant, query, httpapi, mcp_server
```

`importers`, `intake`, `sync`, `feeds` and `exports` are the engine modules allowed to touch
the filesystem or a socket; `statements` is pure (bytes and text in). Network access outside
the engine lives in `llm/` (the vendor SDKs), `httpapi` (a loopback server),
`mcp_server` (stdio) and `layout_sync` (a tailnet listener and client). `query` opens the
store read-only. Every other engine module is pure.

---

## 3. Data model

### 3.1 The definition / occurrence split

This is the central decision everything else leans on.

A **definition** is a plan item: "Rent, $520, monthly, from 2026-01-01, open-ended".
An **occurrence** is that definition landing on a date: "Rent, 2026-11-01".

```
Item (id="d_rent", amount=520.00, recurrence={"rrule": "FREQ=MONTHLY;BYMONTHDAY=1"})
  ├── occurrence 2026-09-01   paid
  ├── occurrence 2026-10-01   paid
  ├── occurrence 2026-11-01   ← overridden to 545.00
  └── occurrence 2026-12-01
```

**Occurrences are never stored as rows.** They are derived on demand. The only
per-occurrence state that is stored is the exception:

| Field on `Item` | Type | Meaning |
|---|---|---|
| `overrides` | `dict[date, dict[str, Any]]` | This occurrence differs — `amount`, `note`, `due`, `priority`, `name`, `tags` |
| `cancelled` | `list[date]` | This occurrence does not happen |
| `paid` | `list[date]` | This occurrence has been settled |
| `shares_paid` | `dict[date, list[str]]` | Per person, per occurrence: who has settled their share |

Two functions resolve everything, and every consumer goes through them:

```python
occurrence_dates(defn, start, end, *, include_cancelled=False) -> list[date]
effective(defn, occ, *, cancelled=None) -> Occurrence
```

`occurrences()` is their composition (dates → resolved rows); `all_occurrences()` does it
across many definitions and sorts. There is no third way to ask what happens in a month.

**`effective()` applies the override; the definition is never mutated by it.** That is why
the ledger can show a plan forward for years without rewriting history, and why
"change next month's rent" is a one-key edit.

**Cancelled occurrences are excluded from money by default and included as rows on
request.** `occurrence_dates(...)` omits them; `include_cancelled=True` returns them so a
ledger can render the row struck through. Every total is computed with them excluded.

### 3.2 The two sign conventions

| | Stored as | Direction comes from |
|---|---|---|
| `Item.amount` | **positive** | `Item.type` (`"income"` / `"expense"`) |
| `Transaction.amount` | **signed** | itself — negative is money out |

`store.entities.signed(node)` is the only place they meet. Use it rather than reading
`amount` directly on anything whose kind you are unsure of.

### 3.3 Entities

All are plain mutable dataclasses in `store/entities.py`, all constructible from a dict
via `X.from_dict(encode(x))` and serialisable via `x.to_dict()`.

**`Item`** — a plan definition.

```python
Item(id, parent_id=None, name="", type="expense", amount=0.0,
     start=None, end=None,                 # date | None; end=None means open-ended
     recurrence=None,                      # see §5.1
     due=None,                             # "1" (day of month) | ISO date | None; see below
     priority=0, tags=[], note="",
     category="",                          # the budget line this funds
     subscription=False,
     shared=None,                          # {"members": [person_id], "split": "even" | {id: amount}}
     overrides={}, cancelled=[], paid=[], shares_paid={},
     ideal=None, cancel_by=None, expanded=False,
     created_at=None, updated_at=None)
```

`due` rule: an ISO date is used as written. A day-of-month is resolved against each
occurrence: on or after the occurrence's own day it is that day of the same month, earlier
means the **following** month (so a bill landing on the 20th with `due="5"` is due the 5th
of next month). A day longer than the month clamps to its last day (`"31"` -> 28 Feb), and no
`due` means due on the occurrence date. Due-soon, overdue, the bills calendar and
notifications all read the one resolved `Occurrence.due`.


Notes:
- `parent_id` gives nesting: a category node holding items, an item holding line items.
  **A node with children contributes no occurrence of its own** — see `leaf_items()`.
- `category` is not in the spec's field table for `Item`. It is required for
  budget-vs-actual to have a join key: transactions and rules both carry a `category`, and
  without one on the item there is nothing to group the plan by. See §9.
- `expanded` is UI-only state that lives in the domain because there is nowhere else for
  a per-row flag to persist.

**`Account`** — `id, name, kind, balance, currency, external_id, high_water`,
plus `provider`, `masked`, `balance_as_of`.
`high_water` is the per-account incremental mark the feed modules advance (the last
`posted` epoch seen). `provider` scopes `external_id`, because two feeds may use the same
id for different accounts. `masked` is the printed number (`****1234`) used to place a
statement that does not name its account, and `balance_as_of` stops an older statement
overwriting a newer balance just because it was imported later.

**`Transaction`** — `id, date, amount, description, account, category, tags, external_id,
fingerprint, source, imported_at, rule_id`, plus `merchant, note, category_source,
category_confidence, needs_review, import_id, status, value_date, currency`.
`fingerprint` is the fallback identity for rows with no `external_id` (§7.2); `rule_id`
records which rule claimed the row so a hand-edit can release it. `merchant` is what the
statement named (rules match on it); `category_source` is `rule|memory|llm|bank|user|detected`
and `category_confidence` is the source's own estimate; `needs_review` mirrors an open
review item; `import_id` points at the statement that produced the row; `status` is
`posted|pending`; `currency` is the line's own currency when it is not the account's.

**`Rule`** — `id, match, category, tags, priority`, plus `name`, `match_type`
(`contains|equals|regex|merchant`), `amount_min`, `amount_max`, `active`, `hit_count`.
`match` remains the pattern. Amount bounds are compared against the transaction's
**magnitude**, not its signed value.

**`Snapshot`** — `date, value`. A net-worth reading. Whether these are captured
automatically is an open decision in the spec; the engine reports what exists.

**`ReviewItem`** — `id, transaction_id, question, reason, options, suggested_category,
status (open|resolved|skipped), answer, resolved_category, created_at, resolved_at`.
Persisted rather than derived: "this one could not be decided" is a promise that must
survive a restart.

**`ImportRecord`** — one statement file that was read, successful or not:
`id, filename, file_hash, source_type, account, rows_total, rows_new, rows_duplicate,
rows_skipped, status, error, imported_at, span_start, span_end`.

**`ChatMessage`** — one assistant turn: `id, role (user|assistant|tool), content` (raw
markdown), `tool_calls`, `raw` (the provider's own content blocks, replayed verbatim when
needed) and `thinking` (the model's reasoning, stored apart from the answer).

**`Note`** — one notepad tab: `id, title, body` (markdown), `order`, `created_at,
updated_at`. The body is stored exactly as typed; the tab order is data, not view state.

**`AuditEntry`** — an append-only record: `id, at, actor` (`user|ai|mcp`), `action, target,
detail`. It lives in the store, so it is backed up and restored with the ledger. It is
capped at 5,000 entries, oldest first, and `detail` is a summary — never a credential or a
whole document.

**`CustomTile`** — a declarative tile definition: `id, title, kind (metric|series|table),
sql, value_column, label_column, x_column, y_column, unit, created_at, updated_at`. The
`sql` is one read-only SELECT; `tiles.run_tile` executes it and maps the columns onto
`WidgetData`. A definition is data, never code.

**`Settings`** — preferences: `currency, lens, anchor, canvases, canvas_active,
enable_bank_sync, animate`, plus `ai_provider, ai_model, ai_effort, ai_base_url, ai_writes,
review_threshold, feed_provider, feed_include_pending,
inbox_poll_minutes, feed_poll_minutes, sheets_enabled, sheets_url, feed_last_sync,
update_checks, update_dismissed, onboarded`. `ai_writes` gates every assistant tool that
mutates the store; credentials never live here (see §4.8). `sheets_hash` is an internal
hash of the last CSV, saved with the store but not exposed through `SETTING_FIELDS`.
Layout sync adds `layout_device_id, layout_device_name, layout_sync_enabled,
layout_sync_port, layout_sync_host, layout_sync_last, layout_tombstones`. The tombstone map
is canvas id → deletion stamp; it is what stops a peer restoring a deleted canvas.

**`StoreDocument`** — `schema_version` plus fifteen lists: `items, accounts, transactions,
rules, goals, tracker, people, snapshots, reviews, imports, messages, notes, audit,
custom_tiles, proposals`.

**`PlacedWidget` / `Canvas`** — layout data: `widget, x, y, w, h, config` on the dot grid,
plus `Canvas.updated_at`, the per-canvas stamp layout sync compares. Layout is *data*, and
the engine never reads it. A frontend may replace this entirely; nothing in the engine
depends on it.

### 3.4 Money is a float

Double precision is exact to well within a cent at any plausible personal scale, and
integer cents would have to be threaded through every analytic. **Totals are rounded only
at display** — `theme.format_money`, in the UI layer.

---

## 4. The store

### 4.1 Where data lives

```
data/                     gitignored, created on first run
  store.db                the whole domain, in SQLite
  secrets.json            DPAPI- or Keychain-encrypted credentials — never logged or exported
  backups/                snapshots, written before any migration or forced replacement
  statements/inbox/       statement files waiting to be read
  statements/processed/   statement files already read
  exports/FY<year>/       generated markdown summaries
  profile.md              the assistant's notes about the user
```

`paths.py` owns these names; nothing else hard-codes a path. `exports/` and `profile.md`
are disposable — the database is the source of truth.

One database rather than a file per entity, because the app's queries span entities: a
budget-vs-actual view reads items *and* transactions, and one database makes that read
atomic and cheap. Settings live in a row inside `store.db` rather than in their own file,
so there is one path rather than two and no question about which is live.

### 4.2 The schema, and why it is derived

`store/db.py` builds the tables from the entities' **own type hints**, so adding a field to
`entities.py` is still a one-line change — the same promise `codec.py` makes for JSON, and
not a hand-written schema that drifts the first time someone is in a hurry.

A field becomes a **real column** when it is a scalar worth sorting, filtering or joining
on — `name`, `amount`, `start`, `priority`, `subscription`, and `type`, which is a `Literal`
of strings and therefore a column rather than a structure. A `list` or `dict` becomes a
**JSON column**: `overrides`, `cancelled`, `paid`, `tags`, `shared` are per-occurrence bags
keyed by a date, and a table each would mean several joins for a query nobody writes.

**`user_version` is the schema marker, not a write timestamp.** A new database is stamped
with `dbm.SCHEMA_VERSION` (6) when it is created. An older database is upgraded on its next
*writable* open: `ensure_schema` creates missing tables, `upgrade_schema` adds missing
columns inside one transaction using each field's dataclass default, and only then bumps
`user_version`. A database written by a newer build is never relabelled, and a read-only
open performs no migration at all. Migration is not incidental: `write_one` would fail on a
row whose entity has gained a column, so an existing store that cannot be upgraded is
refused rather than half-written.

**A failed migration is not corruption.** The store is probed before migrating, so an
`ALTER TABLE` that fails leaves a database that is still readable and is reported as
"could not be upgraded" — it is never moved aside as a corrupt file, and the bytes on disk
are unchanged. A successful migration captures a `pre-migration` revision first (§4.7).
`store.notes` records that the store was upgraded.

**Occurrences are still derived, never stored.** That is the most important property of
this data model and the schema does not change it.

### 4.3 A store with no directory cannot write

`Store(doc=..., data_dir=None)` means **this store has no directory** — an in-memory
database — not "wherever the app keeps its data". `store_path` and `backups_dir` are
`None`, `Store.has_directory` is `False`, and `save()`, `save_settings()` and `backup()`
**raise `StoreError`** rather than quietly writing somewhere.

Only `Store.load(data_dir)` resolves a location, and the entry point passes it explicitly
(`--demo` gets a `tempfile.mkdtemp(prefix="gridfinance-demo-")`, so the dataset is fully
usable and never touches the real data. `scripts/desktop.py --demo` removes that
directory when the window closes; `python -m finance_tool.webapp --demo` does not, so stale
`gridfinance-demo-*` folders in the temp directory are safe to delete). The rule exists because the earlier default — falling back to the
app's real `data/` directory — let a throwaway store write into the user's data. A silent
write to the wrong place is exactly the failure this project keeps designing out, so it is
now a loud one.

**Reading must not be able to write, and SQLite is what enforces it.** `load(create=False)`
opens the file with `mode=ro` through a URI, so a write is refused by the engine rather
than by a flag this code remembers to check — the same reason the read-only tests assert on
`sqlite3.OperationalError` rather than on our own exception. It also does not create the
directory. The `--shot` path uses it, so a screenshot cannot create or edit the store it is
a picture of.

### 4.4 Saving is a transaction

`save()` writes the document — every row, then the settings and canvas order — and commits,
all in one SQLite transaction. **A failure rolls back.** Without the explicit `rollback()`, a
failed save left its `DELETE FROM` sitting uncommitted on the connection and the *next*
commit — even `save_settings` — finished the job; fourteen items went that way.

**A second window cannot silently overwrite the first.** `save()` compares a `generation`
counter in the `meta` table against the one this handle loaded with, and refuses if it has
moved. The store writes the whole document, so two windows are last-writer-wins and the
loser's entries vanish with no warning; one counter turns that into a refusal the user can
act on. `restore()` claims the store by bumping the counter itself.

It writes the **whole** document rather than only what changed, because the editors mutate
entities in place and then commit: the store has no way to know which rows moved. Per-row
writes become the point once a grid edits cells through `update()` one at a time; today the
benefit of SQLite is one file, real transactions, real read-only, and indexed queries.

`atomic_write_json(path, payload)` remains for **JSON exports** — the human-readable copy
taken from Settings. It serialises to `<path>.tmp`, `fsync`s, then `os.replace`s over the
target.

### 4.5 The store is versioned

`Store.version` is a monotonically increasing counter bumped on **every** write
(`save`, `save_settings`, and every mutator). The hook cache is keyed on it, so cache
invalidation is exact rather than time-based. There is no TTL anywhere and there should
never be one.

### 4.6 Loading, quarantine and migration

```python
Store.load(data_dir, *, clock=datetime.now, create=True) -> Store
```

`create=False` is the read-only load described in §4.3: it writes nothing at all, and steps
2 and 3 below report instead of acting. On load:

1. **Missing file** → an empty document; no error.
2. **A file another process is holding** → `StoreBusyError`, and **nothing is touched**.
   `sqlite3.DatabaseError` covers "locked" as well as "not a database", and the two need
   opposite responses: the store lives inside the user's OneDrive folder, so a sync client
   holding it for a second is an ordinary event. Reading that as corruption moved the live
   store aside and opened an empty one — the worst failure this app could have. The entry
   point catches it and prints a sentence rather than a traceback.
3. **A file that is not a database** → the file is **moved** aside to
   `backups/corrupt-store-<stamp>.db`, a note is appended to `store.notes`, and the app
   starts empty. *Moved*, not copied: unlike a bad JSON file, one left in place would fail
   every later open, so there would be nothing to recover from either. If the move itself
   fails — a sharing violation — the app **refuses to start** rather than carrying on, and
   says where the file is. A recovery note never claims a move that did not happen: a
   message describing something that did not occur leaves the user unable to tell whether
   they lost anything.
3. **`user_version` lower than this build** → `backup(reason="pre-migration")` first, then
   the registered migration steps. None are registered at v1; the machinery is tested with
   an injected table, and `store/migrations.py` keeps the pure `vN_to_vN1(doc) -> doc` walk
   for the JSON *export* shape.
4. **`user_version` newer than this build** → refused, file untouched, one note. The version
   is not rewritten, so the store is still readable by whatever wrote it.

`Store.notes` is the channel for "something needs saying". A frontend must surface it
(the reference UI shows it as a Notes section in Settings). Swallowing it is a bug.

`backup(reason)` uses SQLite's own online backup rather than copying the file, so a snapshot
is consistent even if taken mid-write, and a `.db` snapshot restores exactly.

`Store.close()` releases the file. Anything that removes a data directory has to call it
first — an open handle stops the directory being deleted on Windows.

### 4.7 Revision history

```python
store.revision(reason="auto", *, when=None, force=False) -> Path | None
store.revisions() -> list[Revision]
store.restore(snapshot) -> None
store.export_json(destination) -> Path
```

`data/backups/store-<stamp>-<reason>.db` holds snapshots of the database, taken through
SQLite's own online backup so each is consistent even mid-write, and restored *exactly* by
writing a snapshot's contents back into the live connection (never by copying files).

**Automatic snapshots are best-effort; deliberate ones are loud.** `revision()` with the
default reason is throttled to one per `history.AUTOMATIC_INTERVAL`, and a store with no
directory or no write access simply has no history — nobody asked for it. Any other reason
is an act, so it goes through `_require_writable` and is refused if it cannot happen.

**Retention never touches a deliberate snapshot.** `history.expired()` is a pure function
of the time and the revisions: keep everything from the last day, one an hour for a week,
one a day for a year, then drop. Only automatic snapshots are in its answer — the moment
you need a backup is not the moment to find the policy ate it.

**`restore()` takes a snapshot of the present first**, so a restore can itself be undone
from the History page. That is the whole reason the action is not frightening.

`export_json()` writes the human-readable copy — not the store, but the thing you can read,
diff or hand to someone. It is what `atomic_write_json` is still for.

### 4.8 Secrets

`data/secrets.json`, mode `0600` best-effort, holds these keys:

```
llm_anthropic   llm_openai   llm_deepseek
llm_openrouter  llm_custom   feed_redbark
app_pin_hash    layout_sync
```

**Values are encrypted by the operating system.** On Windows they use DPAPI
(`CryptProtectData`/`CryptUnprotectData` through `ctypes`), tied to the Windows account, and
are stored with a `dpapi:` prefix. On macOS the value lives in the login Keychain under
service `GridFinance` and the file holds only a `keychain:` marker; if the Keychain refuses
to store it, the save fails rather than writing plaintext. A plain value is read as legacy
plaintext and re-encrypted on the next save; a `plain:` prefix exists only so tests and a
Linux checkout can round-trip. Copying `store.db` and `secrets.json` to another machine
leaves the values undecryptable, and the app reports that key as unconfigured instead of
failing. Revoking a credential deletes its Keychain item as well as its file entry.

`Secrets.__repr__` prints key *names*, never values, so a credential cannot reach a log
through an f-string. `save_secrets` with nothing in it **deletes the file** — revoking
leaves no residue. There is no field for a bank password, and a test asserts that.

### 4.9 `Store` (writing) and `StoreView` (reading)

**Read through `StoreView`. Write through `Store`.** `StoreView` is a frozen dataclass
with no mutating method on it at all — a hook physically cannot write. There is a test
asserting `add`, `update`, `remove`, `save`, `set_override` and `mark_paid` do not exist
on it.

```python
view.items / accounts / transactions / rules / goals / tracker / people / snapshots
view.item(id) / account(id) / person(id) / rule(id) / goal(id) / transaction(id)
view.item_name(id) / person_name(id)
view.children_of(parent_id) / roots()
view.account_by_external(external_id, provider=None)   # scoped to its feed when given
view.foreign_accounts()          # currency ≠ the app's: flagged, never summed (§8)
view.settings / view.version / view.currency
```

`Store` adds the write path:

```python
store.add(collection, entity) / get / remove / update
store.add_item(item) / update_item(item) / delete_item(id, recursive=True)
# The per-occurrence API of §9 — the only way an occurrence's state changes:
store.set_override(item_id, occ, field, value)
store.clear_override(item_id, occ, field=None)
store.cancel_occurrence(item_id, occ) / uncancel_occurrence(...)
store.mark_paid(item_id, occ, paid=True)
store.mark_share_paid(item_id, occ, person_id, paid=True)
store.split_series_from(item_id, occ) -> (original, tail)
# Canvases:
store.add_canvas / rename_canvas / delete_canvas / reorder_canvas / canvas / active_canvas
store.touch_canvas(id)          # stamp a layout change for sync
# Persistence:
store.save()          # writes both files atomically and bumps version
store.backup(reason)  # copy the store aside; returns the path
```

`split_series_from` is the subtlest one: it ends the original the day before `occ` and
returns a **new** `Item` starting at `occ`, moving any occurrence state at or after `occ`
with the tail. The past is untouched. This is what "change it and everything after" does.

**Mutators bump `version` but do not write.** The caller decides when to `save()`, so a
popout that edits six fields writes once.

### 4.10 Layout sync over Tailscale

`finance_tool/layout_sync.py` moves **only** canvases between devices. A bundle is
`{format: "gridfinance.layout/1", device, generated_at, canvases, tombstones}`. Each canvas
carries its own `updated_at` (ISO-8601 UTC, microseconds) and its widgets; nothing reads
`doc.transactions`, `doc.accounts` or any other ledger table. The format string is checked
before anything else, and a bundle is validated whole — ids, size and position bounds,
widget config as an object, at most 200 canvases and 500 widgets each — so a malformed peer
cannot half-apply a layout.

**Merge is per canvas, last writer wins.** For each incoming canvas: a local tombstone at
least as new as the incoming edit wins (the deletion is kept); otherwise the newer
`updated_at` wins, with a tie going to the deletion. A canvas the peer has and this device
does not is appended. Incoming tombstones delete a local canvas only when they are newer,
and never the last one — the app always keeps a canvas (§7 invariant 14). Tombstones are
pruned after 365 days. Canvas *order* is not synced; it stays local.

**Transport.** `LayoutSyncServer` binds one address and exposes only `GET /health`,
`GET /layout` and `POST /layout`; it has no ledger route. The address must be loopback or a
Tailscale address (`100.64.0.0/10` or `fd7a:115c:a1e0::/48`) — binding a LAN address is
refused. Every `/layout` request must present the shared `layout_sync` key (constant-time
compare); `/health` is open so a peer can be discovered without revealing the key.
`tailscale status --json` supplies the device's own address and the peer list; the CLI is
looked up on PATH and in its standard install locations, never run through a shell.

The listener's callbacks are submitted to the web app's single store worker, so a merge
cannot race an API request or touch the SQLite connection from another thread. Peer calls
use short timeouts and treat every failure as a `LayoutSyncError` (a 400 to the UI), never a
traceback. The web surface is:

| Route | Meaning |
|---|---|
| `GET /api/layout` | status: Tailscale, listener, address, key presence, peers, last result |
| `POST /api/layout` | enable/disable, port, listen host, device name, paired key |
| `GET /api/layout/key` | show (or generate) the shared key; never part of bootstrap |
| `POST /api/layout/key/rotate` | mint a new key and restart the listener |
| `POST /api/layout/pull` / `push` | one peer; push merges both directions |
| `POST /api/layout/sync` | one named peer, or every online peer answering `/health` |

The AI has no tool for layout sync: it is a device-pairing action, not a finance action.

---

## 5. The engine

Four contracts hold everywhere (`design-doc.md` §15), and they are the reason the engine
can be trusted:

1. **Pure.** A function of its arguments and the store snapshot. No clocks, no globals, no
   I/O — except in `importers`, `intake`, `sync`, `feeds` and `exports` (§2).
2. **Read-only over the store.** A query never mutates. (The `Store` mutators above are
   the explicit exception, and they are not engine functions.)
3. **No Qt.** See §1.
4. **Total.** Degenerate input returns an empty or zero result, **never raises**:
   no transactions, a zero denominator, a goal with `target = 0`, a range with no
   occurrences, an inverted date range. If you find an engine function that raises on
   empty input, that is a bug.

### 5.1 `recurrence` — occurrence generation

```python
occurrence_dates(defn, start, end, *, include_cancelled=False) -> list[date]
effective(defn, occ, *, cancelled=None) -> Occurrence
occurrences(defn, start, end, *, include_cancelled=False) -> list[Occurrence]
all_occurrences(defns, start, end, *, include_cancelled=False) -> list[Occurrence]
next_occurrence(defn, after, *, inclusive=False) -> date | None
next_occurrence_of(defns, after) -> Occurrence | None
monthly_equiv(defn, *, amount=None) -> float        # per month; a one-off is 0.0
yearly_equiv(defn) -> float
fires_in(defn, start, end) -> bool
count_in(defn, start, end, *, include_cancelled=False) -> int
recurrence_kind(defn) -> str
rule_of(defn) -> RRule | None
sort_key(occ) -> tuple
clamp_day(year, month, day) -> date
add_months(anchor, months) -> date
```

A definition's schedule is an **RFC 5545 recurrence rule** stored as text under
`recurrence = {"rrule": "FREQ=MONTHLY;BYDAY=2TU"}`. `recurrence = None` (or a rule with no
usable `FREQ`) is a one-off. Supported parts: `FREQ`, `INTERVAL`, `BYDAY` (ordinals such as
`2TU` and `-1FR`), `BYMONTHDAY` (negatives count back from the end), `BYMONTH`,
`BYSETPOS`, `COUNT`, `UNTIL`, `WKST`. Time-of-day and week-of-year parts are parsed and
recorded in `RRule.ignored` rather than refused — a *query* may never fail (§15.4), so an
unreadable rule degrades to a one-off; the **editor** is what refuses, so a typing mistake
never becomes a silent one-off.

The evaluator is `engine/rrule.py` — pure, no Qt, and imported only by `engine/recurrence.py`,
which keeps every public name above and remains the only way anything asks what happens in a
month.

**Month-end clamping is a named rule, not an accident, and it is a deliberate deviation from
RFC 5545.** The standard gives `BYMONTHDAY=31` *no* February occurrence; here it fires on
Feb 28 (29 in a leap year) and Apr 30, so a monthly item on the 31st fires **twelve times a
year** — never skipped, never rolled into the following month. `clamp_day` is the only place
this happens. The same clamping applies to a `BYDAY` ordinal past the end of a month (`5FR`
in a four-Friday month is that month's last Friday) and to a day used as a filter.

**Intervals are anchored, not iterative.** A rule advances by whole periods from `DTSTART`
(`Item.start`), so a monthly interval from the 31st lands on the 31st again in March rather
than drifting to the 28th after passing through February. A recurring item with **no** start
date therefore schedules nothing: there is no phase to anchor to. (It used to take its phase
from the range being asked about, which made the answer depend on the question.)

**`monthly_equiv` is derived from the rule, never counted over a window.** Counting would
give a weekly rule 52 *or* 53 occurrences depending on where the window opened, so the rollup
and the scheduler could disagree about the same plan. `RRule.rate_per_month()` gives the
steady-state rate in closed form for every shape that has one — which is what makes the
existing figures exactly reproducible — and falls back to counting over one 400-year
Gregorian cycle (exactly 20,871 weeks) for the few shapes that do not.

**`monthly_equiv` returns `0.0` for a one-off.** A concert ticket is not a monthly cost,
and averaging it in would understate every subscription on the canvas.

**Ordering is a total order**: `sort_key = (due, priority, name.casefold(), item_id)`. The
id is the final tiebreaker so two same-named, same-priority, same-due items never shuffle
between renders.

`Occurrence` is a frozen dataclass: `item_id, date, name, type, amount (unsigned), due
(a real date), priority, tags, note, subscription, shared, paid, cancelled, definition`.
It carries `.signed_amount`, `.is_overdue(today)`, `.is_due_soon(today, within=7)`.

### 5.2 `periods` — lenses and ranges

A **lens** is the window the whole app looks through: `LENSES = ("week", "month",
"quarter", "year")`.

```python
range_for_lens(lens, anchor) -> (date, date)     # inclusive at both ends
step_lens(lens, anchor, steps) -> (date, date)
previous_range(lens, span) / next_range(lens, span) / lens_containing(lens, span)
normalise_lens(lens) -> str                      # an unknown lens is a month, never an error
sub_ranges(lens, start, end) -> list[span]       # tiles the range at the given resolution
month_ranges / month_starts / week_ranges / each_day / month_grid
label_for(lens, span) -> str                     # "October 2026", "Q4 2026", "5–11 Oct 2026"
day_count_elapsed(span, today) -> int            # for pace; clamped, never negative
contains / clamp_range / days_in
```

Two things worth knowing:

- `sub_ranges` **tiles and clips**. Asking for a year of weeks gives ~52 bars; a week
  that straddles the boundary is clipped, so summing the bars gives exactly the period's
  total and never borrows from a neighbouring month.
- `week_ranges` is Monday-first, matching `iso_week_range`.

### 5.3 `ledger` — totals, summaries, budgets

```python
leaf_items(items) / is_leaf(items, item) / subtree(items, root_id)
totals_in_range(items, start, end, *, leaves_only=True) -> Totals
plan_totals(view, span, *, items=None) -> Totals
actual_totals(view, span) -> Totals
totals_for_transactions(transactions, start, end) -> Totals
totals_for_occurrences(occurrences) -> Totals
ledger_rows(view, span, *, kind="expense", include_cancelled=False) -> list[Occurrence]
ledger_groups(view, span, ...) -> list[LedgerGroup]     # children under their parent node
plan_summary(view, span) -> PlanSummary
budget_vs_actual(view, span, *, today=None) -> list[BudgetRow]
budget_coverage(view, span=None, *, expenses_only=True) -> Coverage
uncategorised_transactions(view, span=None) -> list[Transaction]
bills_in_range(view, start, end, *, include_paid=False) -> list[Occurrence]
overdue_bills(view, today, *, lookback_days=180) / due_soon_bills(view, today, *, days=7)
due_summary(bills, today, *, soon_days=7) -> DueSummary
next_due(view, today) -> Occurrence | None
subscription_totals(view, *, when) -> SubscriptionTotals
monthly_plan_by_category(items) -> dict[str, float]
predicted_income(view, span) -> IncomeProjection
active_on(item, when) -> bool
```

`Totals` is `income, expenses` (both **positive magnitudes**), `count, income_count,
expense_count`; `.net = income - expenses`; `.savings_rate` is `None` when there is no
income rather than a division error. It also has `.plus()`, `.delta_from()`.

Four decisions to keep in mind:

- **`leaves_only=True` by default.** A category node with children is a *group*, not
  something that fires on a date. Without this a node like "Utilities" contributes one
  zero-amount occurrence on its own start date and inflates every count in the app.
- **A cancelled occurrence is excluded from the money and present in the rows.**
  `plan_summary.occurrences` counts scheduled rows *including* cancelled ones, so it
  matches what the ledger renders; `plan_summary.plan` excludes them, so the money is
  right.
- **`budget_vs_actual` plans only over items that name a category.** A budget is a *named*
  category, so an uncategorised expense is not a budget line. Uncategorised *spend* still
  gets a row of its own — dropping it would let a third of real spend leave a budget view
  unremarked (§23/§24).
- **`budget_coverage` measures by count *and* by dollar value**, because a count-only bar
  can pass while the largest transactions sit in Uncategorised. §24's acceptance target is
  ≥80% on both.

### 5.4 `analytics` — history, summaries, projection

```python
history(view, start, end, *, lens="month", net_worth_points=None) -> list[HistoryPoint]
period_summary(view, span, *, lens="month", window_months=12) -> PeriodSummary
metrics(view, span, *, months=12, lens="month") -> Metrics
records(points) -> Records
savings_record(points) -> SavingsRecord
month_over_month(view, span, *, lens="month", periods=6) -> list[HistoryPoint]
forecast(view, span, *, lens="month", history_months=12) -> Forecast
forecast_band(view, span, *, lens="month", history_months=12, confidence=1.0) -> Forecast
net_worth(view) / liquid_balance(view) -> float
net_worth_series(view, start=None, end=None, *, today=None) -> NetWorthSeries
cashflow_links(view, span, *, basis="plan") -> Cashflow
spend_by_category(view, span, *, basis="actual", limit=0) -> list[(str, float)]
spend_by_tag(view, span, *, limit=0) -> list[(str, float)]
daily_spend(view, span) -> list[(date, float)]        # zero-filled: a calendar needs zeros
```

- **Every `HistoryPoint` carries plan and actual for the same span.** Nothing here can
  quietly compare this month's plan to last month's bank statement.
- **A trend with one point has no trend.** Series are returned as they are, however short.
  Suppressing a one-point sparkline is the frontend's job; the number is still true.
- **`Records` reports the sign, not a rank.** `best`/`worst`/`months_positive` — the
  frontend colours by sign, never by rank (§29).
- **`Forecast` is straight-line on the plan**, deliberately: what the plan *implies*.
  `forecast_band` adds a half-width of `sigma · sqrt(periods_ahead)`, where `sigma` is the
  observed month-to-month gap between plan and actual. With fewer than two months of
  actuals there is nothing to measure, so the fallback is 15% of planned monthly spend —
  a wide band, because a guess should look like one.
- **`net_worth` sums every account in the app's currency; `liquid_balance` only spendable
  kinds.** A debt is an account with a negative balance. Foreign-currency accounts are in
  neither.
- **`cashflow_links` balances.** Sources are income plus (if needed) a `Deficit` source;
  targets are spending categories plus an `Unallocated` target. Allocation is
  **proportional** — a stated convention, not a discovered fact — and with the balancing
  term in place each source's links sum to its income *and* each target's links sum to its
  amount. A Sankey that does not balance is not drawable.

### 5.5 `goals`

```python
monthly_income(view) / monthly_expenses(view) / monthly_surplus(view) -> float
linked_monthly(view, goal) -> float
contributions(view) -> dict[goal_id, float]
goal_eta(view, goal, today, *, monthly=None) -> GoalProjection
goal_projections(view, today) -> list[GoalProjection]
savings_rate(view, span) -> float | None
savings_record(view, today) -> SavingsRecord
goal_for_item(view, item_id) -> list[Goal]
```

Where the contribution comes from is the whole design question, and it is resolved in
`contributions()`:

- A **linked** goal is funded by *those* items' monthly equivalents.
- An **unlinked** goal shares the **whole monthly surplus**, in proportion to what the
  goals still need — so two of them cannot both claim the same dollar.
- A deficit plan funds no unlinked goal.

The unlinked pool is the whole surplus and not "the surplus minus the linked
commitments": `monthly_surplus` is income minus every leaf expense, and a linked goal's
savings transfer *is* one of those expenses, so it is already out of the figure.
Subtracting it again made the linked amount vanish from the plan entirely.

`goal_eta` walks the **schedule** for a linked goal, so the goal completes on the date the
money actually lands. That matters for two shapes a rate alone gets wrong: a goal funded
by a single one-off payment has a monthly equivalent of zero but a real completion date,
and a goal whose linked item ends before the target is reached has a rate that says
"eleven more payments" and a schedule that says "never". `eta is None` means not on track,
never "unknown".

### 5.6 `shared` — splits and settle-up

```python
split_members(defn) / is_shared(defn) -> ...
member_shares(defn, occ) -> dict[person_id, float]
user_share(defn, occ) -> float
settled_members / unpaid_members(defn, occ) -> list[person_id]
all_paid(defn, occ) -> bool
occurrence_outstanding(defn, occ) -> float
share_rows(view, start, end, *, include_paid=True) -> list[ShareRow]
people_roster(view, span) -> list[PersonBalance]
who_owes(view, span) -> dict[person_id, float]
owed_summary(view, span, *, top=3) -> OwedSummary
settle_up(view, span) -> dict[str, float] / all_settled(view, span) -> bool
default_span(view, today, *, ahead_days=0) -> (date, date)
even_share(amount, members) / share_of_total(defn, occ, person_id) / splits_are_exact(defn, occ)
```

**Sharing is per occurrence, not per item.** "Has Sam paid me back" is a question about a
specific bill, which is why the paid state lives in `Item.shares_paid[occ]` and why
`all_paid` takes a date.

**An even split divides by members *plus the user*.** The user is one of the people
consuming the subscription, so $12.99 across two housemates and yourself is $4.33 each.
Splitting among members only would double "owed to you". `splits_are_exact` checks an
explicit split *fits inside* the occurrence — an edited split can be made to add up to more
than the bill, and the app should not claim someone owes money nobody was charged.

### 5.7 `tracker` — consumables

```python
tracker_cost_per_use(item) -> float
tracker_total(item) -> float                    # quantity × per-use
tracker_days_elapsed(item, today) -> int | None
tracker_cost_per_day(item, today) -> float | None
tracker_cost_per_year(item, today) -> float | None
tracker_costs(items, today) -> list[TrackerCost]
tracker_total_spend(items) / tracker_annualised_spend(items, today) -> float
```

`per_day` and `per_year` are **`None`** on the day of purchase and for an undated item —
"cost per day" on day zero is not a very large number, it is a question not yet answered.
An unmeasurable rate is not a zero rate, so undated items are omitted from the annualised
total rather than dragging it down.

### 5.8 `detect` — pattern finding

```python
merchant_key(description) -> str
group_by_merchant(transactions, *, expenses_only=True) -> dict[key, list[Transaction]]
is_regular(dates, tolerance=0.35) -> bool
monthly_estimate(amount, interval_days) -> float   # _interval_stats is private
matching_definitions(view, key) -> list[item_id]
detect_subscriptions(view, *, today=None, min_occurrences=2, tolerance=0.35) -> list[UntrackedCharge]
untracked_spend(view, *, today=None) -> UntrackedSpend
recurring_payments(view, merchant=None, *, min_occurrences=2) -> list[RecurringGroup]
upcoming_renewals(view, today, *, days=60, subscriptions_only=False) -> list[Occurrence]
renewal_count(view, today, *, days=60) -> int
days_until_next(item, today) -> int | None
```

`merchant_key` normalises a bank description to a stable identity: digits go (card
references, store numbers, dates), so does a short list of payment-rail vocabulary
(`EFTPOS`, `VISA`, `PURCHASE`, `PTY`, …). "NETFLIX.COM 4482" and "NETFLIX.COM 22/08"
both become `NETFLIX`. An all-noise description yields `""`, and callers skip those rather
than inventing a merchant.

`upcoming_renewals` walks **leaf items**, as every other plan total does: a category node
holding children is a group, and counting it here as well would make the timeline
disagree with the ledger about the same plan.

`is_regular` is the median gap with a coefficient of variation under 35% and a median of at
least 5 days. **Two same-day transactions break regularity**, which is correct — a
"subscription" billed twice on one day is two transactions, not a schedule.

**Detection proposes; it never writes.** Every result is a suggestion the user accepts or
dismisses. There is a test asserting `detect_subscriptions` does not change the store.

### 5.9 `categorise` — rules and suggestions

```python
seed_rules() -> list[Rule]                # 59 shipped defaults
is_seed(rule) -> bool
order_rules(rules) -> list[Rule]
rule_matches(rule, description, merchant=None) -> bool
categorise(description, rules, *, merchant=None) -> Decision
categorise_many(transactions, rules) -> list[(Transaction, Decision)]
uncategorised(transactions) -> list[Transaction]
suggest_rules(view, *, min_occurrences=2, limit=12) -> list[RuleSuggestion]
suggestions_summary(view, *, min_occurrences=2) -> str
recategorise_all(store, *, rules=None, overwrite=True) -> int
accept_suggestion(store, suggestion, *, category=None) -> Rule
ensure_seed_rules(store) -> int
categories_in_use(view) -> list[str]
coverage_by_category(view, start=None, end=None) -> dict[str, float]
```

Two layers, checked in order: the user's rules, then the seeded defaults. The seeded
defaults are **ordinary `Rule` objects** at negative priority — editable and deletable like
any other, so there is no hidden layer that behaves differently from a rule the user wrote.
Negative priority *is* the mechanism that makes a user rule (priority 0 by default) win.

**A keyword shorter than five characters must stand on its own as a word.** "bp" is a fuel
brand, but as a bare substring it is also inside "subprime", and a rule that silently
re-categorises unrelated spending is exactly the quiet wrongness this app exists to avoid.

**`recategorise_all` protects a hand-set category.** A transaction with a category but no
`rule_id` was categorised by hand, and a hand-edit outranks a rule, so re-running skips it
(`protect_manual=True`, the default). A rule the user has just edited still takes effect on
the rows that carry its `rule_id`. Without this, pressing "re-run categorisation" reset
every hand-set category to whatever a rule said, or to nothing.

**The suggestion is the real feature.** Un-categorised transactions are grouped by
merchant key — the same grouping `detect` uses — so "categorise 54 transactions" becomes
"accept these nine rules". Accepting one writes an ordinary rule and re-runs.

### 5.10 `search`

```python
search(view, query, *, limit=40) -> list[Result]
match_score(text, query) -> float | None
kinds_present(results) -> list[str]
```

Matches across item names, categories, tags, notes, transaction descriptions and
categories, people, accounts, goals, consumables, rules and canvas names. Ranking:
exact (1.0), prefix (0.9), word-prefix (0.8), substring (0.6), fuzzy subsequence (0.35);
ties broken by recency then title.

A row's *own* name is scored at full weight; every other field is capped at `SCORE_SUBSTRING`,
so a buried tag can never outrank a title. The cap applies to the weaker fields, not to the
whole row — a transaction whose description prefixes the query keeps its 0.9 even if its
category happens to be an exact match on a weaker field.

### 5.11 `importers` — parse, normalise, identify, reconcile

The pipeline (§19):

```
file ──▶ parse ──▶ normalise ──▶ identify ──▶ store
         csv/ofx   date, signed   external_id
                   amount, desc   or fingerprint
```

```python
# Parsing
parse_file(path, *, source=None) -> ParseResult      # dispatches on content, not just suffix
parse_bytes(data, *, source="upload") -> ParseResult # what a sync response gives you
parse_csv(text, *, source="csv", delimiter=None, column_map=None) -> ParseResult
parse_ofx(text, *, source="ofx") -> ParseResult
parse_camt053(text, *, source="camt053") -> ParseResult
parse_pdf(data, *, source="pdf") -> ParseResult          # pdfplumber, lazy import
detect_columns(rows, headers=()) -> ColumnChoice
find_header_row(rows) / find_first_data_row(rows, start) -> int | None
parse_date(text, *, day_first=True) -> date | None
parse_amount(text) -> float | None
looks_like_amount(text) -> bool
parse_ofx_date(text) -> date | None
infer_date_order(samples, *, default_day_first=True) -> bool
sniff_delimiter(text) -> str

# Identity
fingerprint(when, amount, description, account, source, *, index=0) -> str
plan_import(existing, rows, *, source, account) -> ImportPlan
build_transaction(planned, *, source, account, rules=None, now=None) -> Transaction

# The write path
import_rows(store, rows, *, source, account, rules=None, now=None, skipped=(), warnings=()) -> ImportSummary
import_parse_result(store, parsed, *, account, ...) -> ImportSummary
import_file(store, path, *, account, ...) -> ImportSummary
rolled_up_import_summaries(summaries) -> ImportSummary

# Reconciliation
reconcile(view, *, start, end) -> Reconciliation           # asks
apply_reconciliation(store, result) -> int                 # acts, and bumps version
```

Normalisation produces **one shape** — `RawTxn(date, amount (signed, negative = out),
description, external_id, raw)`, plus the optional `merchant`, `value_date`, `status` and
`category` a statement or feed may know — so nothing downstream cares where a row came
from. Dispatch sniffs the content: `%PDF-` magic, then CAMT's `<Document`/`camt.053`
markers, then OFX, then CSV, using the suffix only as a hint. PDF support needs the
`ingest` extra (§10.15) and reports its absence rather than failing obscurely.

**Column detection, not a fixed schema.** Headers win where they exist; where they do not,
each column is scored against date and amount predicates over a sample, already-chosen
columns are excluded, and position is the last resort. `_NUMERIC_CELL` is deliberately
strict (a cell that is *entirely* a number) because a permissive test scores any
description with digits in it as an amount column. It must work with preamble junk above a
header and with no header at all.

Where there is no header, the row the data *starts* on is chosen by **which candidate read
the most rows**, earliest winning ties — not by "the first row that looks like data" and
not by parse rate. A summary line such as `Period Start,01/09/2026,Opening Balance,1,234.56`
carries a bare date and bare numbers, so it passes the looks-like-data test and then wins
the amount column for itself, making every real row below it unreadable. Counting rows is
what makes the correction safe: a rate would let a one-row suffix that happens to parse
beat a longer prefix, and a junk row in the middle would then cost the good rows above it.

**The delimiter is chosen by what it splits, not by how often it appears.** Counting
characters picks the wrong one for a semicolon export whose descriptions contain commas —
`2026-09-01;COLES, NORTHLAND, VIC;-12,34` — and because the guess is never retried, a
whole valid statement then imports as *zero* rows. Each candidate is instead scored on the
rows it produces: consistency (how many rows share a width) first, then field count.

**Ambiguous D/M vs M/D is decided from the whole column**, not per row
(`infer_date_order`). A statement where one row reads as April and the next as March is
worse than either convention applied consistently; with no evidence it defaults to
day-first.

**An unreadable row is counted and reported**, never dropped. `ParseResult.describe()`
gives "412 read, 7 skipped", and `skipped_samples` names the first few with reasons.

#### 5.11.1 Identity and dedupe — the part that matters most

Keying identity on `date + rounded amount + lowered description` means two genuine
same-day, same-amount, same-merchant transactions — two $4.50 coffees — collide and the
second is **silently dropped**. For a tool whose entire job is reconciliation, silently
dropping a transaction is the worst available failure mode.

So identity is, in order:

1. **`external_id`** — the aggregator's stable id, unique per account. Preferred always,
   and checked *within one batch* as well as against the store, because an id appearing
   twice in one file is the aggregator repeating itself rather than two payments.
2. **`fingerprint`** — the hash above, used *only* for rows with no external id, and
   compared *only* against rows from the same source. It includes a **disambiguator
   index**: within one batch, rows sharing date/amount/description are numbered in file
   order, so both coffees survive (indices 0 and 1) and re-importing the same file
   reproduces the same numbering, so both are still recognised as already present.

Imports report both counts — how many were new, how many were skipped as duplicates. A
skip count that looks wrong is a signal, not noise.

**Reconciliation** needs the same merchant *and* an amount within 2 cents, on a date within
a 10-day window. Asking and acting are two functions rather than one flag: `reconcile`
takes a `StoreView` and answers, `apply_reconciliation` takes the `Store` and writes — so
the write goes through the path that bumps `store.version`. Two transactions cannot both
claim one occurrence.

### 5.12 `sync` — the shared half of a live feed

```python
run_sync(store, secrets, *, today, imported_at=None, transport=None, rules=None,
         provider=None) -> SyncResult
apply_fetch(store, fetched, *, provider, today, imported_at=None, rules=None) -> SyncResult
provider_for(view, secrets=None, wanted=None) -> str
sync_enabled(view, secrets=None) -> bool
high_water_date(store, remote_id, provider=None) -> date | None
```

Redbark is the only feed (§10.3). Its client returns a `FetchResult`; `apply_fetch` owns
the part every feed shares, and `run_sync` is what a screen calls. Stdlib `urllib` only,
no new dependency. The `Transport` protocol is the one seam tests stub: **nothing above it
is protocol logic and nothing below it is.**

- **`today` is required, not defaulted to the clock.** It decides the lookback window,
  so a caller who forgot it would reach for real time and make the run unreproducible.
- **Incremental** by a per-account high-water mark (`Account.high_water`), pulled back by
  `OVERLAP_DAYS = 5` so a late-posted transaction is not missed. The overlap is re-fetched
  and deduped, which is cheaper than a gap.
- **External ids are provider-scoped.** `provider_for` chooses the feed from an explicit
  argument, then `Settings.feed_provider`, then whether the Redbark key exists; a stored
  value naming a feed this build no longer has falls through to the key.
- **Accounts are adopted, not duplicated.** A feed account joins an existing local account
  only when its external id matches under the same provider, or when exactly one local
  account matches its masked number or name **and** its currency.
- **Only matching-currency accounts are imported.** A non-matching one is recorded and its
  balance kept so it is visible, but not one transaction from it is imported and it is
  never summed into net worth.
- **Pending transactions are skipped by default**: a pending row's id changes when it
  posts, so importing it now would duplicate it later.
- **A row whose posted date cannot be read is counted and warned about**, never filtered
  away silently. A transaction that disappears into "no new transactions" is exactly what
  §22 forbids.
- **A failed account is named.** One failed account beside healthy ones is a partial
  success whose `describe()` names it; every account failing is a failed sync, not an
  empty one. A failed account never advances its watermark.

**Failure states are explicit and this is the point of the module.** `SyncResult.ok`,
`.error`, `.needs_reconnect`. A revoked connection (403), a lapsed subscription (402) and
an expired credential all surface as "reconnect required". `describe()` on a failure says
"Sync failed: …" and can never be mistaken for "nothing new". There is a test that asserts
a failed sync and an empty sync produce different results — a failed sync that looks like
"no new transactions" is the failure mode that makes a user stop trusting the app.

### 5.13 `sheets` — a link-shared Google Sheet as a feed

```python
export_url(raw) -> str
parse_csv(text) -> tuple[list[SheetRow], int]
build_fetch(store, rows, *, include_pending) -> FetchResult
run_sheet_sync(store, *, url, today, include_pending, etag="", transport=None,
               imported_at=None) -> SheetOutcome
```

Redbark's Saver plan writes to a Google Sheet but has no API. The sheet is read as CSV
from `docs.google.com`; the link must be shared as "anyone with the link (Viewer)", which
means the link itself is the credential. The UI and docs warn about that exposure.

- **Only Google.** `export_url` accepts `https://docs.google.com/spreadsheets/d/<id>…`
  and keeps the tab's `gid`; other schemes and hosts are refused. The opener follows a
  redirect only to `docs.google.com` or `*.googleusercontent.com`, and responses are
  capped at 8 MB.
- **Change detection.** Google's export endpoint sends no ETag and `Cache-Control:
  no-store`, so each refresh fetches the CSV and hashes it. A hash equal to
  `Settings.sheets_hash` returns an ok, unchanged `SheetOutcome` without parsing or
  importing. Even a forced re-import cannot duplicate rows: identity is the transaction
  id, with the shared importer's fingerprint as the fallback.
- **Same pipeline.** Rows become a `FetchResult` and go through `apply_fetch`, so currency
  policy, account adoption and dedupe are shared. Accounts are matched to local ones by
  name, reusing a Redbark API account's `acct_…` id when there is one; otherwise the row
  gets a sheet-scoped id and the import pipeline adopts or creates the account.
- **Columns.** Redbark's **Transactions only** layout provides Transaction ID, Date,
  Description, Amount, Currency, Direction, Category, Merchant, Account and Status. A
  hand-made sheet needs at least Date, Amount and Account; header names are matched
  case-insensitively with common synonyms.
- **Amounts are major units**, as a spreadsheet shows them; a debit direction makes an
  unsigned amount negative. Rows with no readable date or amount are counted and warned
  about, not dropped silently.
- **Polling lives in the app window.** `/api/sync` refreshes every enabled feed and updates
  `feed_last_sync`; the frontend calls it on the `feed_poll_minutes` interval and shortly
  after launch. Closing the app stops polling.

### 5.14 `update_check` — the latest GitHub release

```python
check(current, *, transport=None) -> UpdateInfo
version(text) -> tuple[int, ...]
is_newer(latest, current) -> bool
```

`GET /api/update` asks `api.github.com/repos/YZhao196/GridFinance/releases/latest` and
compares the tag with `finance_tool.__version__`. **A published Release is the only thing
that counts as an update** — a push to main is not an installable build.

- **Nothing is downloaded or run.** `UpdateInfo` carries the release page and installer
  asset URLs; the app opens the release page in the browser. The desktop bridge's
  `open_url` refuses anything outside `https://github.com/YZhao196/GridFinance/releases/`.
- **Only our own URLs.** A release payload whose `html_url` or asset URL is off-repository
  contributes nothing, even though GitHub supplied it.
- **Failures are a reason, not an exception.** No releases yet (404) is "no update"; a rate
  limit, network failure or malformed payload is returned in `reason` and leaves the app
  running. The frontend checks shortly after launch and hourly while open; the
  `update_checks` setting turns that off, and Settings → About can check on demand.
- **No personal data is sent.** The request has a GridFinance user agent and no account,
  ledger or machine identifier; GitHub sees the usual connection metadata.

---

## 6. The hooks layer

Between the engine and the UI, and Qt-free like everything below it.

### 6.1 The contract

```python
@dataclass(frozen=True)
class HookContext:
    store: StoreView          # read-only facade; no mutation API exists on it
    lens: str                 # "week" | "month" | "quarter" | "year"
    start: date
    end: date
    label: str                # "October 2026"
    today: date               # injected, never read from the clock
    peers: Mapping[str, WidgetData]   # sibling widgets on the same canvas

def hook(ctx: HookContext, config: dict) -> WidgetData | None
```

`config` carries two scope keys, applied by the dispatcher before the hook runs
(`hooks/scope.py`):

| Key | Meaning |
|---|---|
| `account` | An account id, or `"total"` / `"all"` / absent for every account. Only the hooks in `ACCOUNT_SCOPED` read bank data, and only they get a selector in the UI. |
| `include_transfers` | Default false. When false, transactions in `Transfers` or `Credit Card Payment` are removed from the view before the hook sees it. |
| `view` | A named presentation for a merged tile (`hero_pl`, `savings_goals`, `people_roster`, `consumables`). The hook returns the same data; the frontend chooses what to draw. `hooks.views.views_for(id)` lists the options and the default. |

`scoped_context(ctx, config)` returns a context whose `store` is filtered to one account
with transfer-kind rows removed; `HookCache.call` applies it, so every tile inherits both
rules rather than each hook remembering them. `supports_account(hook_id)` tells a frontend
when to draw the selector.

`scope.config_span(ctx, config)` resolves a **per-tile period** for the tiles that ask for
one: `start`/`end` for a custom range, or `period` (a lens) plus `anchor`; absent means the
canvas span. `spent` and `gained` use it, so one tile can show September while the canvas
stays on October.

```python
@dataclass(frozen=True)
class WidgetData:
    value: float | None
    delta: float | None
    series: list[tuple[date, float]] | None
    rows: list[Row] | None
    sign: int | None          # -1 / 0 / +1, for colour pairing
    note: str | None
    extra: dict[str, Any]     # widget-specific extras; never a place to hide the main number

@dataclass(frozen=True)
class Row:
    label: str
    value: float | None
    detail: str
    sign: int | None
    tags: tuple[str, ...]
    target: dict[str, Any]      # navigation hint
    reference: dict[str, Any]   # enough to act on the row: {"kind", "id", "date", ...}
```

Rules:

| Rule | Why |
|---|---|
| **Read-only** | A hook reads the store; it never writes. `StoreView` has no mutation method. |
| **Pure** | Same `ctx`, same output. What makes output cacheable and shots reproducible. |
| **No runtime loading** | Hooks are supplied in code at build time. No plugins directory, no `importlib`. |
| **Band-aware, not band-dependent** | A hook may return only what its band shows, but never different *values* per band. |
| **Absence is `None`** | A hook with no data returns `None`; the tile reads **No data** in place. Never a zero that means "unknown". |

`WidgetData.is_empty` is `value is None and not series and rows is None and not note and
not extra`. Note the asymmetry: an explicitly empty `rows=[]` is **not** empty — it is a
widget with a considered empty state to render (the budget report with no budgets).

`effective_sign` is derived from the value unless set outright — for a figure where up is
bad, set `sign=-1`.

### 6.2 Templates (§28) — derived metrics without a second widget class

```python
ratio(a, b) -> Hook                 # a over b, guarded against a zero denominator
share_of(a, b) -> Hook              # a as a percentage of b
delta(a, b, *, label=None) -> Hook  # a minus b
cumulative(a) -> Hook               # running total across the period
rolling_mean(a, n) -> Hook          # n-period mean, growing in from the left
scale(a, factor) -> Hook
combine(*hooks, op="sum", label=None) -> Hook
as_hook(source) -> Hook             # a callable, or a literal as a constant hook
```

Each takes hooks or plain numbers and returns a hook, so a derived widget is an ordinary
catalogue widget handed a different hook — **not a new widget class**. Series are paired
**on dates, not on position**: two widgets built from different lenses can have different
lengths, and zipping them positionally would silently compare October to August.

There is deliberately no expression parser and no formula box. Anything outside this set is
still just a Python function.

### 6.3 The cache

```python
cache_key(hook_id, config, ctx) -> tuple
HookCache(maxsize=512).call(hook_id, hook, ctx, config) -> WidgetData | None
```

The key is `(hook_id, config, lens, start, end, label, today, store.version, currency,
peers_key)`. Two additions to the spec's stated key are load-bearing:

- **`store.version`** makes invalidation exact rather than timed. There is no TTL.
- **`peers_key`** — a hook that reads its siblings depends on them, so they must be in the
  key or the second of two identical recomputes returns the first one's answer.

A `None` result is cached too: absence is a result, and asking again should not recompute.

**Scope is applied before the hook, so it is part of the contract rather than the key's
implementation.** `config.account` and `config.include_transfers` are in the key like any
other config, and `scoped_context` runs inside `HookCache.call`; two accounts are two cache
entries and can never be served each other's figures.

### 6.4 The 53 hooks

`hooks/library.py` holds one function per catalogue entry, plus `alerts` for the
notification bell, registered by id via `@hook("id")`. `get_hook(id)` and `hook_ids()` are
the lookup. Each is a thin reading of the engine — if a hook needed arithmetic of its own,
the arithmetic would belong in the engine where it can be tested without a display.

`pending_categorisation` reads the review queue rather than the uncategorised total;
`ai_chat` returns the last exchange (raw markdown) for the chat tile's rest state, not a
model call; `alerts` counts open reviews plus imports that failed in the last seven days,
so the bell never carries a permanent badge from old history. `notepad` lists the note tabs
(it never edits them) and `audit_log` reads the append-only record.

`scope.ACCOUNT_SCOPED` names the hooks that read bank transactions or balances; those are
the tiles that offer the account selector, and `supports_account(id)` is the lookup. The
set is deliberately smaller than the catalogue: a plan-only tile scoped to one account
would show zero actual spend against an unchanged plan.

`hooks/views.py` names the presentations of the four merged tiles: `hero_pl` (net, in/out,
trend), `savings_goals` (bars, rows), `people_roster` (rollup, roster) and `consumables`
(rates, grid). `views_for(id)` is the frontend's list; `config.view` chooses one, and the
hook's data does not change. `text_tile` returns the markdown a placed tile carries in its
own `config.text`; it writes nothing, and the frontend saves the text with the canvas
layout. `bills_calendar` groups the
period's expense occurrences by effective due date — the plan, not bank spend. Three hooks
were folded into their larger siblings: `goal_projection` into `savings_goals`,
`owed_to_you` into `people_roster`, and `cost_per_use` into `consumables`. `accounts_overview`,
`top_merchants`, `transactions_recent`, `import_history` and `rules_overview` turn AFM's
pages into tiles without new storage. `spent` and `gained` use
`scope.config_span` for a per-tile period, and `upcoming_expenses` lists the next N days of
plan occurrences.

The six AI tiles (`ai_insight`, `ai_anomalies`, `ai_goal_coach`, `ai_renewal_advisor`,
`ai_canvas`, `ai_tile_builder`) are pure readings too: they compute the facts and rows, and
the tile's action opens chat for narration. No hook calls a provider. `ai_canvas` reads
`ctx.peers` (the placed tile ids); `ai_tile_builder` lists `store.custom_tiles`.

---

## 7. Invariants

If a change breaks one of these, the change is wrong.

1. No module under `store/`, `engine/` or `hooks/` imports Qt. (`tests/test_layering.py`)
2. No engine function reads the clock; `today` is a parameter, and where it is needed it
   is *required* rather than defaulted. (`importers`/`sync` stamp `imported_at`, which is a
   timestamp, not a decision input — that one `datetime.now()` is deliberate.)
3. A query never mutates the store. A hook never mutates the store.
4. No engine function raises on degenerate input.
5. A monthly item on the 31st fires exactly once in every month, clamped, never skipped,
   never rolled over.
6. An override on one occurrence changes that occurrence and no other.
7. Two genuine same-day same-amount same-merchant transactions both survive an import.
8. Re-importing the same file imports nothing.
9. A failed sync can never be mistaken for "no new transactions".
10. A cancelled occurrence is excluded from every total and included in every row list
    that asks for it.
11. `Store.version` increases on every write, and the hook cache is keyed on it.
12. A save is one transaction and **rolls back on failure** — a half-done save must not
    be completed by the next commit — and a store with no directory refuses to write
    rather than choosing a location for itself.
13. A store that cannot be read is preserved, never destroyed and never silently
    overwritten, and the reason reaches the user. A database has to be *moved* aside to be
    preserved, where a JSON file could be left in place.
14. The active canvas is always one that exists; there is always at least one canvas.
15. Money is rounded only at display.
16. Reading never writes. A read-only load creates no directory, copies nothing aside,
    and refuses every write; `--shot` renders through it. (`tests/test_store.py`,
    `tests/test_ui_hardening.py`)
17. A restore can itself be undone: `restore()` snapshots the present before it replaces
    it, and retention never prunes a deliberate snapshot. (`tests/test_history.py`)
18. `monthly_equiv` is a property of the rule, not of the range being asked about, so the
    rollup and the scheduler cannot disagree about the same plan.
19. A store another process holds is **busy, not corrupt**: it is never moved aside, and
    no substitute store is opened in its place. A second window's stale save is refused
    rather than silently overwriting the first. (`tests/test_review_fixes.py`)
20. **Importing never calls the LLM.** Classification is an explicit command run afterwards,
    when a provider is configured. A statement file arriving from a folder cannot spend
    money or take minutes without someone asking.
21. **A failed fetch is not an empty one.** A sync, feed request or LLM call that failed
    carries its reason; it is never flattened into "no new transactions" or "nothing to
    categorise". (`tests/test_sync.py`, `tests/test_feeds.py`, `tests/test_classify.py`)
22. **Transfers are not spending.** Rows in a transfer-kind category are excluded from
    income, expense, savings-rate and budget totals, and transfer detection never replaces a
    category a person or a rule chose.
23. **Credentials live only in `secrets.json` / the OS credential store, encrypted.** They
    are never in `Settings`, never in an export, never in a log or a traceback; a copied
    store reports the key as unconfigured rather than leaking it.
24. **Read-only SQL is read-only in SQLite, not just in a validator.** One SELECT/WITH on a
    `mode=ro` connection, with an authorizer that refuses a write even if the text check
    were bypassed, and a LIMIT that is always applied (clamped to 5,000).
25. **The assistant writes only through the store, only when allowed.** `Settings.ai_writes`
    gates every mutating tool, a `before-ai` revision is captured before the first write,
    and the caller saves once.
26. **The chat transcript stores what the model said, not a rendering of it.** `content` is
    raw markdown; `thinking` and the provider's raw blocks are kept separately so the UI can
    render formatting and expose reasoning without altering the answer.
27. **The AFM migration is read-only on its source and verifies before it claims success.**
    It refuses a destination that already has data unless forced, backs up before replacing,
    and checks row counts and the net total before reporting.
28. **A review decision is a category or an explicit skip.** Resolving without a category
    clears the provisional guess and `needs_review` together; no row is left looking decided
    when it is not.
29. **Every AI and MCP write is audited.** The entry names the actor, the action and its
    target, and the log is append-only, capped at 5,000 entries, and travels with the store.
30. **The assistant changes words, adds plan items and settles one occurrence; it never
    touches imported money.** Categories, notes, rules, upcoming expenses, one occurrence's
    paid/due/skip state, notepad tabs, summaries and the profile — never an imported
    transaction, an account, a balance, a deletion, an import, a bulk recategorisation, a
    setting or a secret.
31. **The assistant can read every table and every computed metric, but no secret.**
    (`tests/test_assistant.py` selects from every table; `read_tile` covers the hooks.)
32. **A tile never counts an internal transfer as spending or income.** The dispatcher
    removes `Transfers` and `Credit Card Payment` rows before the hook runs; only an
    explicit `include_transfers` view gets them back. (`hooks/scope.py`,
    `tests/test_scope.py`)
33. **Account scope is applied by the dispatcher, not by each hook**, and only the
    `ACCOUNT_SCOPED` tiles offer it. Two accounts are two cache keys, so a figure computed
    for one can never be shown for another.
34. **A custom tile is a query, never code.** Its definition is one SELECT and column names,
    validated by running it before saving; execution uses `query.run_query`'s `mode=ro`
    connection and authorizer. A broken query is refused or shown as an error, never run
    against the live store. (`finance_tool/tiles.py`)
35. **An AI tile renders from pure facts.** No hook calls a provider; the tile's action
    opens chat with its facts as context, so the canvas is deterministic and cacheable.
36. **An external assistant cannot elevate a write.** MCP's `ask_finance_assistant` and the
    bridge's `/ask` go through `assistant.chat.send` and `Settings.ai_writes`; they cannot
    bypass a refusal, and every allowed write is audited. The bridge refuses to start
    without a PIN and binds to loopback only. (`assistant_api.py`)
37. **A view switcher changes presentation, not data.** A merged tile keeps one hook and one
    result; `config.view` selects a presentation from `hooks.views`, and the tile's band
    still decides the composition. It is canvas layout state, not a store write.
38. **Layout sync carries layout, never the ledger.** The bundle has canvases, widget ids,
    positions and per-tile config only; no transaction, account, note, message or secret is
    serialisable into it, and the listener has no ledger route. (`layout_sync.py`)
39. **The layout listener is reachable only through the tailnet.** It binds loopback or a
    Tailscale address and refuses a LAN address; every layout request needs the shared key,
    compared in constant time, and `/health` reveals only the app name, version and device
    label. (`tests/test_layout_sync.py`)
40. **A layout merge is per canvas, deletion-aware and store-threaded.** The newer edit wins,
    a deletion wins a tie, the last canvas is never removed, and merges run through the
    same single worker as API writes so SQLite is never touched from a listener thread.

---

## 8. Recipes

**Add a widget.** Add a `WidgetSpec` to `_CATALOGUE` in `ui/widgets/registry.py` (id, name,
group, hook id, bands, default size, floor, summary), write a `@hook("id")` function in
`hooks/library.py`, and a `@renderer("id")` function in `ui/widgets/render.py`. A test
asserts every spec has both a hook and a renderer, and that every spec's default size is at
or above its floor.

**Add a statement format.** Write `parse_x(text, *, source) -> ParseResult` producing
`RawTxn`s, then add its sniffing branch to `parse_file`/`parse_bytes`. Nothing downstream
needs changing: normalisation is one shape. A format that needs a third-party library
imports it lazily and reports the missing extra as a parse warning.

**Add a feed.** Implement `fetch_x(api_key, *, since, today, ...) -> FetchResult` over the
`Transport` protocol, map its rows onto `RawTxn` (`merchant`, `category`, `status`,
`value_date` where the provider knows them), and add the provider to `provider_for` and
the factory that reads `Settings.feed_provider`. Keep the high-water bump inside
`apply_fetch`, so a failed fetch cannot advance it.

**Add an assistant tool.** Add a `ToolSpec` to `assistant/tools.py` and a branch in
`execute_tool`. A read tool needs nothing else; a write tool must check
`Settings.ai_writes`, go through a `Store` mutator, and be covered by the `before-ai`
revision the chat loop already takes.

**Add a recurrence part.** Handle it in `engine/rrule.py` — as a field on `RRule`, a branch
in `_expand()`/`_passes_day_filters()`, a branch in `rate_per_month()`, and a phrase in
`_describe()`. Add a preset to `build_recurrence` in `ui/editors.py` only if it deserves one:
anything else is already reachable through the editor's custom field, which is the point of
having adopted a standard syntax rather than a menu. A part that is understood but unusable
goes in `IGNORABLE`, which surfaces it to the editor instead of dropping it silently.

**Change the schema.** Add the field to the entity **with a default**, and bump
`SCHEMA_VERSION` in `store/db.py` when it becomes a column. On the next writable open,
`upgrade_schema` adds the missing columns transactionally after a `pre-migration` backup, so
old rows take the default and stay readable. For the JSON export shape, add
`vN_to_vN1(doc) -> dict` to `MIGRATIONS` in `store/migrations.py`.

**Replace the frontend.** Delete `ui/`, keep everything else. You will need: `paths`,
`store` (load/save/mutate), `engine` (all numbers), `hooks` (the widget data contract), and
`demo.demo_store()` if you want a screenshot harness. `tests/` will need the `ui`-specific
files removed; the ~500 non-UI tests should pass unchanged, which is the check that the
backend really is decoupled.

---

## 9. Where the spec is silent, and what was decided

Recorded because these are judgement calls, not transcription.

| Question | Decision | Why |
|---|---|---|
| How do plan items join to transaction categories? | Added `Item.category` | The spec gives transactions and rules a category but not items, so budget-vs-actual had no join key. Without it the comparison has nothing to group by. |
| How is identity stored for dedupe? | Added `Transaction.fingerprint` | §21 requires a fingerprint fallback; nothing in the field table holds it. |
| Where does a sync high-water mark live? | Added `Account.high_water` | §22 requires it persisted per account. |
| Is a shared split divided by members or by members + user? | Members **+ the user** | The user is one of the people consuming the subscription. Splitting among members only would double "owed to you". |
| What is a "budget" for budget-vs-actual? | A *named* category | An uncategorised plan line is not a budget; uncategorised *spend* still gets its own row. |
| Where does the ledger's headline total come from? | The engine's plan total, not the sum of rows | Rows include cancelled occurrences for the user to see; the money must exclude them. |
| Which bands do the "Tall/Full" widgets render at? | Added width bands to five list widgets and three full-width charts | §27 requires a widget to render acceptably at its floor. 27 of 35 declarations match §29's table exactly; the 8 differences only *add* bands, none remove one. The alternative reading — raise those floors to 8 columns so they never render narrower — would change the seeded canvas. |
| How are derived metrics exposed? | `ratio`, `share_of`, `delta`, `cumulative`, `rolling_mean`, `scale`, `combine` | The spec names five templates and says the set is not closed. Two were added because they are the same kind of shorthand. |
| What happens to unreadable import rows? | Counted, with reasons, in `ParseResult.skipped`; a synced row with no readable date gets a warning and a count | §32 requires "412 read, 7 skipped"; §22 forbids a dropped transaction that looks like a successful sync. |
| Does re-running categorisation overwrite a hand-set category? | No | A hand-edit outranks a rule. `protect_manual=False` is there for the rare caller who wants the rules to win. |
| Does an unlinked goal share the surplus minus the linked commitments? | No — the whole surplus | The linked savings transfer is already an expense in the surplus. Subtracting it again lost it. |
| Asking whether a transaction paid an occurrence, vs marking it | Two functions: `reconcile` (view) and `apply_reconciliation` (store) | Marking through a read-only facade both breaks §15.2 and skips the version bump the hook cache depends on. |
| Does importing run the LLM categoriser? | No — never | A dropped file must not spend money or block on a network call. Classification is an explicit follow-up command; unclassified rows stay visible as uncategorised. |
| What is a transfer? | Equal-and-opposite rows in **different** accounts within 3 days, at least $1, matched one-to-one | A maximum matching rather than first-come pairing, so one large row cannot consume the partner a smaller pair needed. User- and rule-set categories are never overwritten. |
| Are provider category hints trusted? | Only on an exact taxonomy match, and never on transfers or `Uncategorised` | A feed's category is a guess from someone else's vocabulary; it must not become a transfer that vanishes from spend, or an "uncategorised" label that hides a row from review. |
| Where does the assistant's authority stop? | `Settings.ai_writes`, default **off**, `ai_confirm` default **on**, and a `before-ai` revision | The model can be wrong; the revision makes a bad tool call an undo rather than a loss. With writes off every mutating tool refuses and the model is told so. Tools in `ai_tools_off` are refused inside `execute_tool`, not just hidden from the chat. |
| How is the PIN stored? | A salted PBKDF2-SHA256 hash in `secrets.json`, never the PIN | The bridges compare a hash; older unsalted SHA-256 hashes still verify until the PIN is changed. Five wrong attempts lock the surface for five minutes. |
| Does the HTTP API write? | No | It exists to expose the read-only CDR shape to another local tool. Every route opens the store with `create=False` and a request that would need a write is a 404/503, not an action. |
| How does the AFM migration handle a foreign or partial database? | Refuse before writing | A migration that half-imports is worse than one that does not start. Missing required tables, unreadable rows, or a destination holding any data all stop it, and `--dry-run` lists the same refusals. |

### Known gaps

- **Tab from a ledger row straight into its amount** (§31) is not implemented. Tab moves
  between fields within a popout; it does not jump from a row to its editor.
- **Skipped-row line numbers** in an import summary are relative to the file with blank
  lines removed, so they can be a few lines off in a file that has them. Reporting-only.
- **Net-worth snapshots** are read but never captured automatically — the spec leaves the
  schedule undecided (§38). `net_worth_series` reports whatever readings exist.
- **None of §10's features has a frontend surface yet.** Chat, import/inbox, feed and
  provider settings, the review dialog, the SQL console and the PIN screen are backend-only.
  `FRONTEND.md` §11 lists them so the redesign picks them up.
- **IBM Plex Sans is not bundled.** `ui/app.py` looked in `assets/fonts/` for TTF/OTF and
  otherwise resolved the first available system family from a candidate list. Qt cannot
  load the design system's woff2. Bundling the OFL-licensed TTF is still the open step.

---

## 10. The AI Finance Manager features (schema v2)

Every user-facing capability of the former AI Finance Manager now has a backend here. The
port kept GridFinance's shape: the engine computes, `None` is absence, hooks stay pure, and
nothing imports Qt. What is new is a set of store-writing *services* (import, review,
classification, transfers) and, above the engine, the packages a future frontend or a local
tool can call: `llm`, `assistant`, `query`, `httpapi`, `mcp_server`.

### 10.1 Statements — `engine/statements.py`

Pure parsers, text or bytes in, `ParseResult` out. No file access.

```python
parse_camt053(text, *, source="camt053") -> ParseResult
parse_pdf(data, *, source="pdf") -> ParseResult
```

CAMT.053 is namespace-agnostic and accepts base64-wrapped documents. Balances come from
`OPBD`/`CLBD`, identity from `AcctSvcrRef` (with a fallback when the file repeats one), and
the entry's own currency is kept. PDF parsing tries `pdfplumber` tables first and falls back
to text, using the header row to locate amount and balance columns rather than assuming
positions; wrapped description lines are joined. Both report what they guessed in the
result's warnings, and `ParseResult.meta` carries the account name, masked number, closing
balance and date, and statement period.

`clean_description` and `guess_merchant` are shared: the merchant is what rules match on,
so it is extracted once at parse time and stored on the row.

### 10.2 Intake — `engine/intake.py`

```python
resolve_account(store, parsed, wanted=None) -> Account | str   # str is the reason
import_path(store, path, *, account=None, move_processed=False, processed_dir=None,
            now=None) -> ImportOutcome
scan_inbox(store, *, folder=None, processed_dir=None, account=None, now=None,
           save=True) -> list[ImportOutcome]
```

One statement file is one `ImportRecord`, **including a failed import** — a history that
omits failures is a history that cannot explain a missing month. Account resolution is
explicit id → masked number → unambiguous name → the sole account → refusal; a currency
mismatch is a refusal, not an import into the wrong ledger. File-hash idempotency is scoped
per account, so the same statement filed twice contributes nothing.

`scan_inbox` reads every file in `data/statements/inbox/`, moves each one to `processed/`
only after the store has been saved, and saves **once** for the whole scan. A file that
cannot be read stays in the inbox and is recorded as an error, not deleted.

### 10.3 Live feeds — `engine/feeds.py`, `engine/sync.py`

```python
fetch_redbark(api_key, *, since, today, include_pending=False, transport=None) -> FetchResult
run_sync(store, secrets, *, today, imported_at=None, transport=None, rules=None) -> SyncResult
```

Redbark is the one live feed. It speaks through the existing `Transport` protocol, so
tests stub the wire and nothing above it is protocol logic. Pagination is followed to the
end and a truncated page is an error, not a short ledger. Pending rows are skipped unless
`Settings.feed_include_pending`; a provider category is applied only on an exact taxonomy
match, never to a transfer or to "uncategorised".

`run_sync` picks the provider from an explicit argument, then `Settings.feed_provider`,
then the Redbark credential, and keeps a per-account high-water mark with the five-day
overlap. An account that failed is named with its reason; `SyncResult.ok` is true only if
every requested account succeeded. A feed account is adopted as an existing local account
only when exactly one account matches its masked number or name **and** currency.

### 10.4 Categories, review, classification, transfers

`engine/categories.py` is the taxonomy: leaf names, a `kind` (`expense|income|transfer`),
parent lookup and the two reserved names `Transfers` and `Uncategorised`. Transfer-kind
rows are excluded from spend and income by `analytics` and `ledger`.

`engine/review.py` is the persistent queue:

```python
queue(store, txn, *, question=None, reason="low_confidence", options=None,
      suggested_category="", suggested_confidence=None, now=None)
open_items(view) / open_count(view) / find_open(view, transaction_id)
resolve(store, review_id, category, *, make_rule=False) / skip(store, review_id)
resolve_transaction(store, transaction_id, category, *, source="user")
```

Queueing is idempotent on the transaction. Resolving with a null or blank category is an
explicit "no category": it clears the provisional guess and `needs_review` rather than
leaving a row that looks decided. Making a rule from a review uses the merchant as a
`match_type="merchant"` rule, and offers retro-application.

`engine/classify.py` is the staged classifier: rules, then merchant memory, then the LLM in
chunks of 40. It applies a category at or above `Settings.review_threshold` with its source
and confidence; below it, the guess is stored as a suggestion and queued. A missing key
queues with `no_ai`, a provider failure with `ai_error`, and both surface their reason.
**Import never calls this.** Transfer and Uncategorised are not offered as answers.

`engine/transfers.py` detects equal-and-opposite rows in different accounts within three
days (at least $1) using a maximum bipartite matching, then files the pairs as `Transfers`
without touching a category a person or a rule set. The matching matters: greedy pairing can
consume the partner a later, smaller pair needed.

### 10.5 Exports — `engine/exports.py`

```python
financial_year(when) -> str / fy_bounds(fy) -> (date, date)
summary_markdown(view, fy) -> str
export_year(store, fy, *, out_dir=None) -> Path
export_all(store, *, today, out_dir=None) -> list[Path]
ensure_profile(path=None) -> Path
```

Australian financial years (July–June), written to `data/exports/FY<year>/summary.md`.
`ensure_profile` creates `data/profile.md` once and never overwrites it. A store with no
directory refuses to export rather than picking a location — the same rule as §4.3.

### 10.6 `llm/` — providers

A provider-neutral `Protocol` (`Provider`) with neutral messages, tool specs and
classification results, and two implementations:

- **Anthropic**, with extended thinking (a budget, and a fallback when the model rejects
  it) and verbatim raw content blocks.
- **OpenAI-compatible**, covering OpenAI, DeepSeek, OpenRouter, any custom BYOK endpoint
  (`custom`, with its own base URL and key) and a local Ollama endpoint; reasoning content
  is captured where the provider exposes it. Ollama needs no key and accepts a host with or
  without `/v1` (normalised). `factory.list_models` discovers each provider's catalogue:
  Ollama through `/api/tags`, Anthropic through `/v1/models`, and the OpenAI-compatible
  providers through `{base}/models` with the saved key. Classification omits
  `response_format` for Ollama because not every model accepts it; the tolerant JSON parser
  handles the reply. A model without tool support raises a message naming the model rather
  than a raw 400.

The vendor SDKs are imported lazily inside the provider, so the core stays dependency-free.
`factory.resolve/build/get_provider/provider_status/test_key` turn `Settings` + `Secrets`
into a provider and a human-readable reason when one cannot be built (no key, no model, no
SDK). There is **no module-level cache holding a plaintext key**; a cache, if added, keys on
a hash. `json_object` tolerates fenced or prose-wrapped JSON, because a parser that rejects
what a model actually returns is a parser that fails in production.

### 10.7 `assistant/` — the chat loop

```python
build_system(store, *, today) -> str
finance_context(store) -> str
execute_tool(store, name, arguments, *, today, save=True) -> dict
load_history(store, limit=HISTORY_LIMIT) / clear(store)
send(store, user_text, *, provider, today, now=None, save=False) -> dict
```

Up to `MAX_TOOL_ROUNDS = 8` tool rounds, then a final answer with tools disabled. All 31
tools are bound to GridFinance: `get_finance_context`, `search_transactions`,
`get_spending_summary`, `list_uncategorised`, `list_review_items`, `list_categories`,
`set_category`, `create_rule`, `add_note`, `write_summaries`, `read_profile`,
`append_to_profile`, `list_recurring`, `upcoming_expenses`, `late_payments`,
`settle_bill`, `save_goal`, `update_bill`, `list_notes`, `read_note`, `create_note`,
`append_to_note`, `add_expense`,
`create_custom_tile`, `list_custom_tiles`, `run_custom_tile`, `list_audit`, `read_tile`,
`query_sql`, `list_documents`, `save_document`.

**Files** (`store/documents.py`). Attached and kept files live in `data/files/<id>/<name>`
with a `files` record. Routes: `GET/POST /api/files`, `PATCH/DELETE /api/files/<id>`,
`POST /api/files/<id>/open`; `/api/chat` also takes `files` (name and base64 data) and
`file_ids`. PDFs and images go to the provider as attachments, text files as
`<untrusted_file>` blocks, at most 5 files and 20 MB per message; Word and Excel files are
kept but not read. While any message in the history has a file, or was written while one was
there or after a tool answer quoted a document's name or note, every write is queued for
approval (`ChatMessage.tainted`). Bytes are deleted only after the store has saved.

`read_tile` evaluates any hook by id, with a lens and anchor, and returns its `WidgetData`
— that is how the model reads computed metrics (budget pace, projections, predictions)
that are not columns in a table. `query_sql` covers every table. Together they give the
assistant read access to the whole backend without importing a module or opening a second
store.

Mutating tools are gated by `Settings.ai_writes`; before the first write the loop captures a
`before-ai` revision. Every write goes through the `Store`, and the caller decides when to
save, so a failed tool round is not made durable by the chat loop itself. Every successful
write appends an `AuditEntry` with the actor (`ai` or `mcp`). The transcript persists
`content` as raw markdown, `thinking` separately, and the provider's raw blocks verbatim,
because Anthropic requires its thinking blocks replayed on a later turn. History is
repaired before sending: an incomplete tool round is trimmed and consecutive user turns are
merged, so a half-saved transcript cannot make every later turn fail.

### 10.8 `mcp_server.py`

`create_server(store=None, *, today=None, data_dir=None)` and `main()` expose the same 27
tools over stdio MCP, plus **`ask_finance_assistant(message, context="")`**, with
`finance://context` and `finance://accounts` resources. The delegation tool calls
`assistant.chat.send` with the configured provider and the same `ai_writes` gate; it is not
in the finance model's own tool list, so the assistant cannot call itself. FastMCP 1.x is
preferred and `mcp.server.mcpserver` (2.x) is the fallback. When no store is injected the
server opens a fresh one per call; a write is permitted only under `Settings.ai_writes`, a
`before-ai` revision precedes the first one, and the store is saved only when the tool
returned `{"ok": true}` — a refused or failed call changes nothing.

### 10.9 `query.py` — read-only SQL

```python
run_query(sql, *, path=None, limit=200) -> {"columns": [...], "rows": [...], "count": n}
```

One SELECT or WITH statement, on a `mode=ro` connection, with a SQLite authorizer as the
real enforcement rather than a keyword blocklist. Comments and string literals are removed
before the statement is checked, so a semicolon inside a description is not mistaken for a
second statement, and a `LIMIT` is always applied by wrapping the query. The schema help is
derived from `db.TABLES`, so it cannot drift from the store.

### 10.10 `httpapi.py` — the local API

```python
hash_pin(pin) / Api / make_server(...) / serve(*, data_dir=None, pin_hash=None,
                                               host="127.0.0.1", port=8000) / main()
```

A stdlib `ThreadingHTTPServer` on the loopback interface only, exposing the read-only
CDR-shaped endpoints — `/cds-au/v1/discovery/status`, `/cds-au/v1/banking/accounts`, and
per account `/balance` and `/transactions` with paging — plus `/health`. An account may be
addressed by its external id or as `acc_<id>`. A PIN is mandatory: it is compared as a
salted PBKDF2-SHA256 hash from `secrets.app_pin_hash` (legacy SHA-256 hashes still verify
until changed), via `Authorization: Bearer` or `X-PIN`. Each request opens the store with
`create=False`; a missing, corrupt or busy store is a 503 rather than an empty answer, and
paging preserves the caller's filters. It never writes.

**The assistant bridge.** `assistant_api.py` is a second loopback server, on `8765`, with a
different shape because it can delegate to the finance AI. `ASSISTANT_API.md` is the
user-facing guide to both this and the MCP server:

```python
Api(data_dir, pin_hash, provider_resolver=None, today=None)
serve(*, data_dir=None, pin_hash=None, host="127.0.0.1", port=8765,
      provider_resolver=None, today=None)
main(argv=None) -> int
```

| Route | Does |
|---|---|
| `GET /health` | Liveness, no PIN. |
| `GET /context` | The finance context text. |
| `GET /hooks` | Every hook id and the account-scoped set. |
| `GET /models` | Provider, model, configured state, and the model names that provider reports. |
| `GET /tiles/{hook}?lens=&anchor=&account=&include_transfers=` | One tile's `WidgetData`. |
| `POST /query` `{"sql", "limit"}` | A read-only SELECT through `query.run_query`. |
| `POST /ask` `{"message", "context"}` | Resolves the configured provider and calls `assistant.chat.send(..., save=True)`, returning the reply and tools used. |

The PIN is **mandatory**: `main()` refuses to start without `secrets.app_pin_hash`, and
every route except `/health` requires `Authorization: Bearer <PIN>` or `X-PIN`. Reads open
the store with `create=False`; `/ask` opens it writable because the assistant may save its
transcript and any allowed tool write. The bridge never elevates: `Settings.ai_writes`, the
`before-ai` revision and the audit log apply exactly as they do in the app. Bodies are
capped at 1 MB; requests are never logged.

### 10.11 `migrate_afm.py` — the one-way migration

```python
plan(afm_db, *, allow_live=False) -> (StoreDocument, Settings, Secrets, MigrationReport)
migrate(afm_db, data_dir, *, force=False, dry_run=False, allow_live=False) -> MigrationReport
main(argv=None) -> int        # scripts/migrate_afm.py is a thin wrapper
```

The source is copied to a temporary snapshot before it is read, so opening it cannot create
a `-shm` beside the user's database; a non-empty write-ahead log is refused unless
`--allow-live`. Required tables and columns are validated, then accounts, categories,
transactions (cents → dollars, merchant, notes, provenance, per-line currency), rules
(bounds, match types, order-preserving priorities), open reviews, import history, chat
transcript, settings and DPAPI-encrypted keys are mapped. Fingerprints are recomputed with
the same function the importer uses, so a later re-import recognises the migrated rows.

Nothing is written unless every row mapped and the migrated total equals the source total.
A destination with any data is refused without `--force`; force backs up the database,
secrets and profile, then **moves the old files aside** and rolls them back if a move fails.
Secrets and the profile are written before the store, so a failure before the store exists
can simply be retried. `--dry-run` prints the same refusals as `problems` and exits non-zero
when there are any. The report names every skipped row and every warning; nothing is dropped
silently.

### 10.13 What the assistant may write

The assistant may change **words** and add **plan items**, but it never touches imported
money or an account balance. `Settings.ai_writes` is the master switch; with it off every
tool below refuses and says so.

| Surface | Allowed | Why |
|---|---|---|
| Transaction category, transaction note | Yes (`set_category`, `add_note`) | Annotations, one row at a time, reversible, audited. |
| Categorisation rules | Yes (`create_rule`) | Deterministic, and the retroactive rows are reported. |
| Upcoming expenses (plan items) | Yes (`add_expense`) | One planned expense at a time. It is the plan's expectation, not a transaction or a balance; audited and undoable. |
| One occurrence's state | Yes (`settle_bill`) | Marks it paid or unpaid, moves its due date, or skips/unskips it — one occurrence, never the series. A late-arriving payment can be settled this way; the change is audited and a revision is taken. |
| Savings goals | Yes (`save_goal`) | Creates a goal or changes its target or saved amount; audited and undoable. |
| A document's details | Yes (`save_document`) | Keeps an attached file, or changes a kept one's name, category, dates or note; it cannot delete one. |
| A plan item | Yes (`update_bill`) | Its amount, name or last date; never deleted. Audited and undoable. |
| Notepad tabs | Yes (`create_note`, `append_to_note`) | The user's own scratch space; the assistant may add and append, never delete or rename. |
| The profile file | Append only (`append_to_profile`) | Durable facts the user asked it to remember. |
| Markdown summaries | Yes (`write_summaries`) | Generated files; the database remains the source of truth. |
| Custom tile definitions | Yes (`create_custom_tile`) | One read-only query and column names, validated by running it; the model never supplies code, and it cannot delete a tile. |
| Imported transaction amounts, dates, accounts, balances | **No** | That is the ledger itself, not a note about it. |
| Deleting transactions, notes, rules or tiles | **No** | The user deletes; an AI cannot remove evidence. |
| Bulk recategorisation, transfer filing | **No** | Changes many financial rows at once; the user runs it. |
| Imports, inbox scans, feed syncs | **No** | Filesystem and network actions, not annotations. |
| Settings, secrets, PIN, revisions, restore | **No** | Security and recovery stay in the user's hands. |

MCP and the assistant bridge follow the same table with `actor="mcp"` / the same AI gate.
Every allowed write appends an `AuditEntry`; the audit is the record of what the model did,
and the `before-ai` revision is the undo. Neither surface can turn a refused write into an
allowed one.

### 10.14 What the assistant can read

- **Every table.** `query_sql` runs one read-only SELECT on a `mode=ro` connection with an
  authorizer; the schema help is derived from `db.TABLES`, so a new table is readable the
  day it exists. A test selects from every table.
- **Every computed metric.** `read_tile` evaluates any registered hook with a lens and
  anchor and returns the same `WidgetData` the canvas would show, so budget pace, forecasts,
  predictions and goal projections are readable without being stored.
- **The user's words.** `list_notes` / `read_note`, `read_profile`, the chat transcript via
  SQL, and `list_audit` for what changed.
- **Custom tiles.** `list_custom_tiles` and `run_custom_tile` read the definitions and
  their results, on the same read-only connection.
- **Never a secret.** No tool returns `secrets.json`, an API key or the PIN; the database
  does not contain them in the first place.

### 10.15 Dependencies and entry points

Core remains **stdlib only**. `pyproject.toml` declares optional extras:

| Extra | Adds | Without it |
|---|---|---|
| `ingest` | `pdfplumber` | CSV, OFX and CAMT.053 still work; a PDF import reports the missing extra |
| `ai` | `anthropic`, `openai` | no assistant or LLM classification; the reason is surfaced |
| `mcp` | `mcp` | the MCP server cannot start; everything else works |
| `desktop` | `pywebview` | no native window; the loopback web run still works |
| `dev` | `pytest` | — |
| `all` | all of the above | — |

Entry points: `python -m finance_tool.mcp_server` (stdio MCP),
`python -m finance_tool.httpapi` (read-only CDR API using the stored PIN),
`python -m finance_tool.assistant_api` (PIN-required assistant bridge on 8765),
`python -m finance_tool.webapp` (the loopback web app), `scripts/desktop.py` (the window
entry point both installers package), and `python scripts/migrate_afm.py --help`. The
backend is otherwise imported, not launched.

**Packaging.** Windows builds with `windows/GridFinance.spec` + Inno Setup via
`scripts/build_windows.ps1`; macOS builds `GridFinance.app` with `macos/GridFinance.spec`
and wraps it in a DMG via `scripts/build_macos.sh`. The macOS bundle is ad-hoc signed by
default, or Developer-ID signed with the hardened runtime and notarised when
`MACOS_SIGN_IDENTITY` / `MACOS_NOTARY_PROFILE` are set. Because a `.app` is replaced on
install, `paths._writable_root()` sends a frozen macOS build to
`~/Library/Application Support/GridFinance`; a frozen Windows build still keeps `data/`
beside the executable.

Both specs collect the lazily imported SDKs with `include_py_files=False` — their modules
are already in the PYZ, and copying every `.py` again shipped a readable second copy
(28 MB for `anthropic` + `openai`). `pdfplumber` and `mcp` are named explicitly rather
than collected whole. The PDF renderer (`PIL`, `pypdfium2`/PDFium, `pdfplumber.display`)
is excluded because `parse_pdf` calls only `extract_text`/`extract_tables`, which use
pdfminer; the MCP CLI, client OAuth helpers, `uvicorn`, `jsonschema`, `multipart` and
`setuptools` are excluded because the stdio server never reaches them. `cryptography`,
`starlette` and `sse_starlette` stay: MCP 2 imports them at module level even for stdio.
`GRIDFINANCE_ENTRY` overrides the entry point for a build-only self-test that runs under
the same Analysis and excludes; on Windows that test parses a PDF and lists all 28 MCP
tools in the frozen bundle. The trimmed Windows app is ~62 MB instead of ~115 MB.
