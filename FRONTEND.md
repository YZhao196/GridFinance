# Frontend specification — build handoff

> **Update, 2026-12-07.** The production shell now uses the Programs · Desktop design
> system: a rail, topbar, compact view head and the same tile canvas. This document
> remains the interaction and behaviour reference for that canvas; the visual shell and
> tokens are defined in `frontend/src/design/` and `frontend/src/theme.css`. The original
> visual implementation is preserved in `Frontend v1/`.

**Status, 2026-12-04: implemented.** The Preact + TypeScript frontend lives in `frontend/`
and is built into `finance_tool/static/`. This document remains the specification it was
built against: the interaction model, every surface, the component inventory, the build
order and the acceptance criteria.

It is derived from `design-doc.md` (the product spec), `BACKEND.md` (the contract the
frontend reads), and `hooks/library.py` (the hook ids the frontend binds to). Where the
implementation and this document disagree, the interactive mockup and the shipped
behaviour win.

Read with `BACKEND.md` open. Where this document names a figure, the engine computes it —
the frontend renders, it does not calculate. That is §1's law and the reason the numbers on
two different widgets can never disagree.

**This document does not make creative decisions.** Colours, typefaces, icon assets, radii,
spacing values and motion curves come from the existing design system (`design-doc.md` §30)
through the theme module; Appendix C makes that boundary explicit. What is specified here is
behaviour, geometry, content and data binding.

**How to read it.** §1–§9 are the build contract (data, chrome, grid, tiles, grids,
catalogue, keyboard, states, accessibility). §10 records the decisions that were open. §11
specifies every remaining surface. §12 covers custom tiles. Appendices A–H are the surface
map, component inventory, design-input boundary, state model, backend checklist, build
order, manual acceptance script and definition of done.

---

## 1. What the backend hands you

Nothing here needs re-deriving. Every widget is one `@hook("id")` call through
`hooks/cache.py`, which memoises on `(hook_id, config, lens, anchor, store.version)`.

```python
WidgetData(
    value:  float | None,              # the one big number
    delta:  float | None,              # change vs the previous period
    series: list[tuple[date, float]] | None,
    rows:   list[Row] | None,
    sign:   int | None,                # -1/0/+1, for colour; derived from value if unset
    note:   str | None,                # a short trailing remark
    extra:  dict[str, Any],            # per-widget; see the catalogue below
)

Row(
    label: str,
    value: float | None,
    detail: str,                       # the secondary text on the right
    sign: int | None,
    tags: tuple[str, ...],             # render as chips
    target: dict,                      # usually a slice/segment the row came from
    reference: dict,                   # what to OPEN when the row is activated
)
```

Five rules the frontend must respect, because the backend relies on them:

| Rule | What it means for you |
|---|---|
| **`None` is absence, not zero** | `WidgetData.is_empty` is what makes a tile read **No data**. A `rows=[]` is *not* empty — it is a considered empty state you must render. Never draw a `0` where the answer is "unknown". |
| **One point is not a trend** | `has_series` is false below two points. Show the number, suppress the chart. |
| **Never compute a competing figure** | If you want a percentage, ask the hook for it. Two paths to one number is the §1 failure. |
| **`reference` is enough to act** | Activating a row should open what `reference` names without re-deriving what the row meant. |
| **Hooks are pure and cached** | The same inputs give the same output. Your render must be a function of `WidgetData`, or the cache will show you the wrong thing. |
| **Transfers are not spending** | Every tile receives a view with transfer-kind rows removed (§4.6). Do not add them back except in a history view that explicitly asks. |

`reference["kind"]` is one of: `item`, `person`, `consumable`, `category`, `month`, `goal`,
`charge`, `suggestion`, `review`, `import`, `chat`, `note`, `audit`, `account`, `merchant`,
`transaction`, `rule`, `tile`, `slice`, `period`. Each maps to one editing surface (§6.5).

---

## 2. Chrome

Three fixed pieces — the rail, the header and the palette — plus one floating control, the
notification bell (§2.4). **Every option is a popout** (§27) — the app has no menubar, no
toolbar, no status bar, no modal settings dialog.

**What that means in practice.** There is no strip of global commands (File / Edit / View),
no row of icon buttons, and no settings window that dims the app behind a scrim. An action
appears on the thing it acts on, or in the command palette. A settings or editing surface
opens as a *popout*: an anchored, non-blocking panel that leaves the canvas visible, moves
focus into itself, and closes on `Escape`. A true **modal dialog** is reserved for a decision
that cannot be half-made — deleting data, and the review queue — and even those name exactly
what they will do.

### 2.1 The nav rail

| | |
|---|---|
| **Width** | 248px at rest (`--w-rail`). The sidebar button in the rail header collapses it to 64px (`--w-rail-collapsed`), icons only. There is no keyboard shortcut for it. |
| **Contents** | A header (brand and the collapse button), a **Canvases** group with one entry per canvas, in creation order, then *Add canvas*; a **Workspace** group with the page entries (**Spreadsheets**, **Pending** and the other pages); **Settings** pinned to the foot. |
| **Entry** | 32px tall (`--h-rail-item`), a 16px icon, then the name on one line, ellipsised, with a count on the right: the canvas's tile count, or the number of pending reviews on **Pending**. |
| **Caption** | The canvas name **as the user typed it** — never transformed, never uppercased. |
| **Icon** | Chosen from the canvas *name* by keyword (`Bills` → receipt, `Runway` → trend). A name with no keyword gets a generic grid. |
| **Active** | `aria-current="page"`: a filled background, ink at full strength, and a 2px accent bar on the left edge. |
| **Hover** | A hover fill, ink one step brighter. |
| **Order** | Canvases appear in the order the API returns them. There is no drag-to-reorder in the UI (the `POST /api/canvases/<id>/move` endpoint exists but nothing calls it). |
| **Canvas actions** | Rename…, Duplicate and Delete are in the canvas menu in the view head, not on the rail entry. Delete is **disabled with a reason in the item** when it is the last canvas. |
| **Keyboard** | Entries are buttons: `Tab` reaches them and `Enter` / `Space` activates. |
| **Fixed entries** | **Spreadsheets** opens the Sheets page (every transaction), **Pending** opens the review queue, **Settings** opens the settings page. They cannot be renamed, reordered or deleted. |
| **Counts** | The counts above are the only ones on the rail. The notification bell (§2.4) reports the same pending work. |

### 2.2 The app header

**60px tall, full width, `BG_APP`.** Deliberately thin: it is the only chrome a canvas gets.

| Position | Element | Behaviour |
|---|---|---|
| Left | **Canvas name**, `heading-04`, `TEXT` | The active canvas's name. Click to rename in place — an inline text field, `Enter` commits, `Escape` reverts. |
| Right, first | **`‹` period step** | Steps back one unit of the current lens. 32px hit target. Hover `BG_HOVER`. |
| Right, middle | **Period label**, `body-compact-01`, `TEXT_SECONDARY` | e.g. `October 2026`. **Clicking it opens the lens menu** — week / month / quarter / year — plus *Today*. |
| Right, next | **`›` period step** | Same, forward. |
| Right, last | **`⋯` overflow** | The canvas menu: Edit layout (`Ctrl+E`), Add widget, Rename…, Duplicate, Delete. |

Rules:

- The stepper and the label sit **together**, not as separate chrome, because every widget
  shares one lens (§28) — the lens has to be visible and adjustable somewhere, and anywhere
  else would make it a second header.
- The header shows the **period the whole canvas is looking at**, not a per-widget period.
- When a tile selection is active (P&L trend → donut), the header mirrors it as one chip
  after the period label: `Filtered: June 2026 ×`. The `×` clears that tile's
  `config.selected` and re-runs it. There is no separate filter bar; see §10.
- No button in the header is eager. Nothing in the header writes without a popout.

### 2.3 The command palette

`Ctrl+K` for commands, `Ctrl+F` for search. One surface, two modes.

| | |
|---|---|
| **Size** | Width 560px, centred horizontally, 20% from the top. `RADIUS_LARGE`, `SHADOW_OVERLAY`. |
| **Field** | 44px tall, no border, `body-compact-02`. A `search` icon at 16px, left. |
| **Results** | 34px rows. Label left, group right in `label-01` `TEXT_MUTED`. **Matched characters in `HIGHLIGHT`** — not bold, not underline. |
| **Keys** | `↑`/`↓` move, `Enter` runs, `Escape` closes. The highlighted row is a `BG_SELECTED` fill. |
| **Empty** | One line: `No commands match "xyz".` — never a blank panel. |

Search covers **all canvases**, not just the visible one, and results carry the canvas name.

**Command set.** The palette ships with: *Add widget*, *Edit layout*, *Open assistant*,
*Import statements*, *Find transfers*, *SQL console*, *Settings*, *Go to Pending*, *Show
welcome*, *Export all*, *Migrate from AI Finance Manager*. Every command is also reachable
from the surface it belongs to; the palette is a shortcut, not the only path.

### 2.4 The notification bell

A floating control, present on every canvas and every page.

| | |
|---|---|
| **Position** | Top right of the canvas, 24px from the right edge and 12px below the 60px header. It floats over the tiles and does not scroll with them. |
| **Shape** | 48px circular button, `BG_CARD`, 1px `BORDER`, `SHADOW_OVERLAY`, a `bell` icon at 20px centred. Hover raises the fill one step. |
| **Badge** | An 18px circle at the button's top-right, `PRIMARY` fill, `label-01` in `TEXT_INVERSE`. It shows the `alerts` hook's `value`; above 9 it reads `9+`. At zero the badge is **absent**, not a `0`. |
| **Click** | Opens the notifications popout anchored to the bell: one row per alert, `review` rows for the categorisation queue and `import` rows for a statement that failed in the last seven days. Each row opens what its `reference` names. A footer reading `Go to Pending` opens the review queue. |
| **Keys** | `Ctrl+.` focuses it; `Enter` opens the popout; `Escape` closes it. |
| **Empty** | The bell stays; the popout says `Nothing needs attention.` — it never opens blank. |

The count comes from one hook (`alerts`) and the Pending page reads the same queue, so
resolving a review clears the badge without a refresh. The bell **counts only what someone
can act on** — open review items and recent import failures — not old notes or history.

---

## 3. The grid

The canvas is a grid of tiles. This section is the geometry; §4 is what goes inside one.

### 3.1 Geometry

| Quantity | Value | Why |
|---|---|---|
| **Columns** | as many **24px cells** as the window fits | A tile's `x`/`w` are stored in dots and *not rewritten* on resize; a wider window adds dots to the right, it never stretches a tile. |
| **Cell** | **24 × 24px** | Square, so a horizontal step and a vertical step are both one dot. |
| **Column gap** | **16px** | Between tiles. |
| **Row gap** | **16px** | Between tiles. |
| **Pitch** | **40px** both ways | One dot per cell. |
| **Outer margin** | **32px** left/right, **24px** top | `spacing-07`. One dot is the only minimum; a tile snaps one dot per step. |

A tile's pixel rect is:

```
columns    = floor((usable_width + 16) / 40)
x_px       = 32 + column * 40
width_px   = w * 40 - 16
y_px       = 24 + row * 40
height_px  = h * 40 - 16
```

### 3.2 The dot grid

- **One square dot per cell**, centred in the 16px gap: a 40px lattice on both axes.
- **Radius 1px**, colour `GRID` — the faintest ink in the app, deliberately
  fainter than any divider.
- **In edit mode** the dots switch to `GRID_EDIT`, one step brighter. The grid
  becomes legible exactly when it matters and is nearly invisible when it doesn't.
- **Dots never appear inside a tile.** A tile paints its own `BG_CARD` fill over them.
- **Every tile edge sits at the same 8px offset from the nearest dot**, so a move or
  resize of one dot lands on the lattice exactly where it started.
- **The dots are not interactive.** They are a ruler, not a target.

### 3.3 Unbounded, with a fixed cell

- **Down is free.** Dragging a tile past the bottom of the visible area extends the canvas.
- **Headroom.** ~480px of droppable space is always kept below the last tile, so there is
  somewhere to drop without first scrolling. It shrinks to that minimum, never to zero.
- **Across is as wide as the window.** The column count follows the window; a saved layout
  wider than a narrow window scrolls horizontally rather than shrinking its tiles.
- **Empty space below the last tile is normal** — the dot grid continues. It is not a
  layout bug and must not be "fixed" by centring or stretching anything.

### 3.4 The band table

A tile recomposes at five boundaries. **A band is a different composition, not a scaled one**
— the same widget at Compact and at Wide share no layout, only data.

| Band | Condition | Renders |
|---|---|---|
| **Compact** | `w ≤ 6` | One number, one label, at most one spark. No axis, no legend, no rows. |
| **Standard** | `w` 7–15 | Number + delta, or a small chart. |
| **Wide** | `w ≥ 16` | Number + delta + series, side by side. |
| **Tall** | `h ≥ 4` | Adds a list under the summary. |
| **Full** | `w ≥ 24` | The ledger and table compositions. |

Rules:

- **Tall and Full compose with a width band**, not instead of one. A 24-wide, 5-tall tile is
  *Wide + Tall + Full* and renders all three behaviours.
- **Band boundaries are inclusive at the lower edge**: exactly 6 dots is Compact, exactly
  7 is Standard, exactly 16 is Wide.
- **A widget must be acceptable at its floor.** That floor is the smallest span where it
  still says something true. Below it, the drop snaps back.
- **Degrade, never lie.** If a band needs a series and only one point exists, show the number
  and drop the chart. If a band needs rows and there are none, render the widget's empty
  state — *not* a blank tile.

---

## 4. Tiles

A tile is a **card**: `BG_CARD` fill, a 1px `BORDER` outline, and the design system's
`RADIUS_MEDIUM` card radius. The product spec's older numeric radius line is superseded by
the system's card classification; the token, not this document, owns the value.

### 4.1 The tile header row

Every tile has one, at the top, inside the padding. Four slots, left to right.

| Slot | Contents | Type | Alignment |
|---|---|---|---|
| **Left** | The widget's name, sentence case, exactly as the catalogue spells it (`Due soon / overdue`, not `DUE SOON / OVERDUE`) | `label-01`, `TEXT_MUTED` | Left |
| **Right, before the note** | The view switcher, on merged tiles only (§4.8): the current view's name | 20px-high text select, `label-01`, `TEXT_MUTED`, borderless until hover | Right |
| **Right, before the view switcher** | The account selector, on account-scoped tiles only (§4.6): `Total` or one account | 24px-high compact select, `label-01`, `TEXT_SECONDARY`, borderless until hover | Right |
| **Right** | The widget's `note` from `WidgetData`, when there is one (`+12 uncategorised`, `3 subscriptions`) | `label-01`, `TEXT_MUTED` | Right |
| **Far right, edit mode only** | Drag handle (6-dot grip), then `×` | `TEXT_MUTED`, 16px | Right |

Behaviours:

- **The account selector changes one tile, not the canvas.** It writes `config.account`,
  the hook re-runs, and other tiles keep their own scope. `Total` means every account.
- **The header row is skipped entirely when the tile is too short** — if the tile cannot fit
  the header *and* one line of content, spend the pixels on the figure. A widget squeezed to
  its floor should not caption itself.
- **Height** is one line of `label-01` (16px) plus `spacing-01` (2px).
- **`×` removes the tile immediately.** It is not destructive to data — the tile is a view —
  so it does not confirm. `Ctrl+Z` does not restore it; the tray does.
- **The grip is the drag target for the whole tile** in edit mode, but the *body* is also
  draggable so the user does not have to aim.
- **In edit mode the header is always shown**, even on a short tile, because that is where
  the affordances live.

### 4.2 The body

The rest of the tile, below the header, inside the padding.

- **Padding:** `spacing-05` (16px) on all four sides, minus whatever the band budget allows at
  Compact, where it drops to `spacing-03` (8px).
- **The figure is `heading-04` at Wide, `heading-03` at Standard, and `FS_MICRO`
  in a strip at Compact**, set in the token set's mono style with tabular figures so digits do not shift
  as they count.
- **Sign is colour *and* a glyph.** A negative figure always prints `−` (U+2212, not a
  hyphen). Sign uses the theme's positive and negative tokens, always paired with the glyph;
  the theme owns the hues.
- **A figure that would overflow its tile clamps its type rather than escaping** — the tile
  is the container, the number is the guest.

### 4.3 States

| State | Treatment |
|---|---|
| **Rest** | `BG_CARD`, 1px `BORDER`, `RADIUS_MEDIUM`. |
| **Hover** | `BG_HOVER`, border to `BORDER_LIGHT`. Cursor becomes a pointer if the tile is clickable. |
| **Focus** | A 2px `FOCUS` ring (white in Gray 100), drawn *by you* — Qt will not draw one on a custom-painted widget. |
| **Dragging** | A 60% opacity ghost of the tile follows the cursor. The original stays put until drop. |
| **Drop target** | The ghost snaps to the nearest free cell and shows its outline. Legal targets are highlighted; illegal ones are not offered. |
| **Settling** | 120ms `OutCubic` ease-out, no bounce, no elastic. Neighbours reflow in the same 120ms. |
| **Empty** | The tile stays in place and reads **No data** (`WidgetData.is_empty`). The grid does not reflow. Never a zero, never a blank frame. |
| **Considered empty** | `rows=[]` is *not* empty — render the explanatory state the hook intends. |

### 4.4 Edit mode

Entered with `Ctrl+E` or the overflow menu; exited with `Done` or `Escape`.

- Drag, resize and remove are **inert outside edit mode**. A click on a tile in normal mode
  acts on the tile's data, never on the tile.
- **Resize** by dragging any edge or corner; the tile snaps to whole cells on drop.
- **Below the floor** the tile snaps back to its minimum with the 120ms ease-out. No error,
  no dialog, no explanation.
- **Keyboard parity:** arrows move the focused tile one cell; `Shift`+arrows resize it.
- **The tray** appears along the bottom in edit mode: every library widget not on this canvas,
  grouped by the same menu categories as §4.5, with the ones already placed shown as such
  and not draggable.
- Tiles already placed show their header affordances; tiles not placed show only a name.

### 4.5 The tile menu

One catalogue, reached two ways: `+ Add widget` in the header overflow, and the edit-mode
tray. Both show the same categories in the same order. **The categories are fixed**, not
user-editable; the merge candidates in §6.6 do not change them until a merge is decided.

| Category | Tiles |
|---|---|
| **Cash flow** | Hero P&L · Incoming ledger · Outgoing ledger · Weekly P&L · Plan vs actual · Month-by-month table · Predicted income · Gained · Recent transactions |
| **Bills & subscriptions** | Due soon / overdue · Subscription list · Cost summary · Renewal timeline · Untracked charges · Upcoming expenses · Bills calendar |
| **Budgets** | Budget pace · Budget vs actual · Budget report |
| **Spending** | Daily spend · Category donut · Spending composition · Spend by tag · Spent · Top merchants |
| **Insights** | Metric strip · Record months · P&L trend |
| **Savings & net worth** | Goals · Cumulative savings · Savings record · Net worth · Liquid-balance forecast · Accounts |
| **People & shared** | People · Consumables |
| **Review** | Uncategorised review · Pending categorisation · Categorisation rules |
| **Assistant** | AI chat · Insight digest · Anomaly watch · Goal coach · Renewal advisor · Ask this canvas · Tile builder |
| **Notes & system** | Notepad · Text · Import history · Audit log |

| | |
|---|---|
| **Size** | 420px wide, anchored under `+ Add widget` or above the tray. `RADIUS_LARGE`, `SHADOW_OVERLAY`. |
| **Search** | A field at the top filters across names and hook ids. `↑`/`↓` move, `Enter` adds, `Escape` closes. |
| **Rows** | 34px: tile name left, hook id in `TEXT_MUTED`, and `On this canvas` (disabled) when already placed. |
| **Sections** | Category headers are sticky while scrolling; a category with every tile placed is still listed, dimmed, so the catalogue never looks smaller than it is. |
| **Empty** | `No tiles match "xyz".` — never a blank menu. |

### 4.6 Account scope and transfers

**The account selector** appears in the header of the tiles that read bank data, and only
those. It has two states: `Total` (every account) and one specific account, shown by name
with its masked number. The selection is stored in that tile's `config.account`; `total`
means all. A store with no accounts hides it. The scoped tiles are:

> Hero P&L · Weekly P&L · Uncategorised review ·
> Pending categorisation · Untracked charges · Net worth · Budget pace · Metric strip ·
> Record months · P&L trend · Category donut · Month-by-month table · Budget vs actual ·
> Liquid-balance forecast · Spending composition · Plan vs actual · Cumulative savings ·
> Savings record · Spend by tag · Daily spend · Budget report · Top merchants ·
> Recent transactions · Spent · Gained

The plugin/plan tiles — ledgers, goals, subscriptions, people, consumables, renewals —
deliberately have no selector: the plan is not held in a bank account, and scoping one to
an account would report zero actual spend against an unchanged plan.

**Transfers are never spending.** Before any tile hook runs, the store view it receives has
transactions in `Transfers` or `Credit Card Payment` removed. Internal movement between the
user's own accounts must not inflate income, expenses, budgets, savings or the calendar.
This is a dispatch rule (`hooks/scope.py`), not a per-hook choice, so a new tile inherits it.
A tile that genuinely needs the rows may set `config.include_transfers = true`; a
transaction-history view is the intended case. Rows not yet filed as a transfer are not
silently guessed at — run transfer detection to file them.

### 4.7 The per-tile period

**Spent** and **Gained** answer for a period the user picks on the tile, independent of the
canvas lens. A compact period select sits in the header beside the account selector:

| | |
|---|---|
| **Options** | This month · Last month · This quarter · Last quarter · This year · Last year · Custom… |
| **Presets** | Write `config.period` (`month` / `quarter` / `year`) and `config.anchor` (an ISO date inside the chosen period), then re-run that tile's hook. Other tiles keep the canvas lens. |
| **Custom** | A small range popout with two date fields, Apply and Reset. It writes `config.start` and `config.end`; an inverted or unreadable range is refused in the popout, never applied. |
| **Label** | The tile's `note` is the resolved period (`September 2026`, `1–30 Sep 2026`), so a tile that ignores the canvas period says so. |
| **Persistence** | The choice lives in the tile's config and survives a restart. Clearing it returns the tile to the canvas period. |

### 4.8 The view switcher

The four merged tiles carry a **tiny view select** in the header. It changes which
presentation of the same data is shown; it never changes the data, the period, the account
or the store. The options come from `hooks.views.views_for(hook_id)`; the choice is written
to that tile's `config.view`.

| | |
|---|---|
| **Control** | 20px high, text only with a chevron, `label-01`, `TEXT_MUTED`; no fill until hover, then `BG_HOVER`. It shows the current view's label, not an icon. |
| **Behaviour** | Selecting an option writes `config.view` and re-renders the tile. Other tiles keep their own view. The default is the first option and is used when `config.view` is absent or unknown. |
| **Bands** | The band still decides composition: each view has a Compact form (below), and a view never hides the tile. When the header is skipped because the tile is too short, the default view applies and the control is not drawn. |
| **Keyboard** | `←`/`→` cycle the options while the control has focus; the menu uses the usual arrow/Enter keys. |
| **Persistence** | `config.view` lives with the placed tile and survives a restart. It is presentation, not a store write. |

| Tile | Views | Compact form |
|---|---|---|
| **Hero P&L** | **Net** (default) · In / Out · Trend | Net: the figure. In / Out: two stacked figures. Trend: sparkline over the net. |
| **Goals** | **Bars** (default) · Rows | Bars: the first bar plus `+N`. Rows: the first row plus `+N`. |
| **People** | **Rollup** (default) · Roster | Rollup: the total. Roster: the largest balance plus the people count. |
| **Consumables** | **Rates** (default) · Grid | Rates: the annualised figure. Grid: the count and total spend. |

---

## 5. Data grids

Two places need a real table: the **ledger tiles** (incoming/outgoing, at Tall and Full) and
the **Sheets page**. They share one column grammar, because a ledger that reads differently
from a spreadsheet of the same rows is a bug in the reader's head.

### 5.1 The column header row

| | |
|---|---|
| **Height** | 32px. |
| **Background** | `BG_SOFT`. |
| **Border** | None except a 1px `BORDER` line along the **bottom** edge only. |
| **Label type** | `label-01`, `TEXT_MUTED`. |
| **Alignment** | **Left, always** — including over right-aligned numeric columns. The header names the column; the numbers align to their decimal. |
| **Case** | **Sentence case** (`Amount`, `Due`, `Paid`, `Cancelled`). Never `AMOUNT`. |
| **Padding** | 6px vertical, 8px horizontal. |
| **Sticky** | The header row does not scroll vertically with the body; it stays pinned. |
| **Sort** | Clicking a header sorts by it, ascending, toggling to descending on the next click. The sorted column shows a `chevron_down`/`chevron_up` 16px after the label. Sorting is **view state only** — it never rewrites the store. |
| **Stretch** | Exactly one column takes the slack — the descriptive one (Description, Item, Match). Every other column has a fixed width. A grid whose columns stop two-thirds across the window looks broken. |

### 5.2 Rows

| | |
|---|---|
| **Height** | 34px comfortable, 26px tight, chosen by the band. |
| **Gridlines** | Horizontal hairlines in `BORDER`; no vertical rules. |
| **Hover** | `BG_HOVER` on the whole row, including the gutters. |
| **Selected** | `BG_SELECTED`, text unchanged. Selection is by row, not by cell. |
| **Money** | Right-aligned, mono, tabular figures, two decimals. `−` for negatives. |
| **Chips** | Tags render as pills: `RADIUS_FULL`, `BG_TAG`, `label-01`, 4px horizontal padding. |
| **Overflow** | `+19 more` in `TEXT_MUTED`, right-aligned, as the last row — never a scrollbar inside a tile. |

### 5.3 Activating rows and cells

- **A row is a target.** Clicking it opens the editor its `reference` names (§6.5). This is
  the whole point of `reference`: the row knows what it is, so the frontend does not guess.
- **The whole row is the hit area**, not the label. A 4px-wide text run is not a button.
- **Double-click a cell to edit it in place** — a text field for text, a picker for a
  category or account, a checkbox for a boolean. `Enter` commits, `Escape` reverts, `Tab`
  moves to the next editable cell in the row.
- **Editing commits through the store**, so `store.version` moves and every other tile
  re-reads. A grid that wrote around the store would leave the canvas showing stale numbers.
- **A cell that cannot be edited is not editable.** Do not accept a keystroke, store it, and
  change nothing — the row's derived fields (an occurrence's date, an item's type) are
  read-only and must look it.
- **Deleting asks first.** An edit can be undone; a delete cannot. The dialog names the row.

---

## 6. The catalogue

52 widgets. Each has one `@hook("id")` for its data; the chat, notepad and text tiles also
accept input, and custom tiles run their own saved query. **Bands are composition, not
scaling** — a widget listed at Compact and Wide refers to two layouts.

Floors below are the smallest span at which the widget still says something true.

### 6.1 Glance — the everyday canvas

| Widget | Hook | Bands | Floor | What it shows, and what you can do |
|---|---|---|---|---|
| **Hero P&L** | `hero_pl` | C / S / W | 3×3 | The period's P&L in one tile. **Compact** shows net; **Standard** adds the `In` / `Out` line and the delta against the previous period; **Wide** shows `In` / `Out` / `Net` as three figures plus the 5-month sparkline from `extra.series`. Count-up on period change (`MS_COUNT` 700ms), note under it. Clicking a figure opens the ledger that feeds it; clicking the period label opens the lens menu. **Views: Net / In / Out / Trend** (§4.8). |
| **Incoming ledger** | `incoming_ledger` | T / F | 6×4 | A data grid (§5) of income occurrences. Columns: Date · Item · Amount. Each row carries a recurrence glyph when the item repeats, its due date, a paid toggle, a priority dot and tag chips. **Activating a row opens that item's occurrence popout.** At Full it names every row; at Tall it shows as many as fit and ends with `+N more`. |
| **Outgoing ledger** | `outgoing_ledger` | T / F | 6×4 | The same, expenses, with the total at the top right. |
| **Spent** | `spent` | S / W / T | 4×3 | Total expenses for the period chosen on the tile (§4.7), not the canvas lens. Rows break the total down by category at Tall; each opens that category. The note states the period (`September 2026`). The account selector scopes it. |
| **Gained** | `gained` | S / W / T | 4×3 | Total income for the tile-selected period, with rows by income category at Tall. Same period and account selectors; the note states the period. |
| **Weekly P&L** | `weekly_pl` | S / W | 4×3 | Paired in/out bars, one pair per week of the period, from `extra.series` and `extra.weeks`. **Hovering a bar shows that week's dates and both figures** in a tooltip on `BG_INVERSE`. Clicking a bar retargets the header's period to that week. |
| **Due soon / overdue** | `due_soon` | C / S | 3×3 | Amber count of what is due within 7 days, and a red token for what is already overdue. **Colour and word always together** — `3 due soon`, never a bare coloured dot. Below, two figures: `Overdue $3.5k` and `Due soon $98`. Clicking opens the filtered ledger of exactly those rows. |
| **Upcoming expenses** | `upcoming_expenses` | S / W / T / F | 6×4 | The next N days (default 30, configurable) of plan expenses as a list: due date, name and amount, in date order. The figure is the total. Clicking a row opens the occurrence. Empty reads `nothing due in the next 30 days`. |
| **Goals** | `savings_goals` | S / W / T | 4×3 | One bar per goal at Standard: name, `saved of target`, projection. Tall switches to rows: saved, target, projected completion and monthly contribution. The figure is total saved; each row opens the goal's projection. **Views: Bars / Rows.** |
| **Cost summary** | `cost_summary` | S / W | 4×3 | `monthly` figure, then `Count` / `Yearly` / `Owed` in a footer strip. Clicking `Count` opens the subscription list; `Owed` opens the people roster filtered to debtors. |
| **Bills calendar** | `bills_calendar` | W / T / F | 8×4 | **Borderless.** Seven columns of weekdays, one cell per day, showing the plan's bills due that day from `extra.days`: name, amount and paid state, with `extra.peak` scaling the marker. Hovering a day lists its bills; clicking one opens the occurrence, and clicking empty space opens that day in the ledger. No spending heatmap; this is the plan, not the bank. Empty reads `No bills this month`. |
| **Subscription list** | `subscription_list` | T / F | 6×4 | Data grid of recurring costs: name, monthly equivalent, next due. Rows show unpaid shares as `waiting on Sam`, and offer a **mark-paid** action in the row. Activating a row opens the item. |
| **Recent transactions** | `transactions_recent` | T / F | 6×4 | Newest first in the canvas period: date · merchant or description · account · category · amount, with a **review** chip where one is open. Clicking a row opens the transaction popout. At Tall it shows as many as fit and ends `+N more`. Transfer-kind rows are absent by default. |
| **Uncategorised review** | `uncategorised_review` | C / S | 3×3 | One sentence from `note`: `54 uncategorised · review 9 suggested rules`. The number is a **link** — clicking opens the review dialog, which is one of the two surviving dialogs (§27) because it is a bulk accept/reject task. |
| **Pending categorisation** | `pending_categorisation` | S / W / T | 4×3 | The classifier's queue: payments it could not settle on its own. `value` is the count; rows name the merchant, the amount, and what the AI thought (its suggested category and confidence) or why it could not guess (`AI is unsure`, `no AI key`, `AI error`). Activating a row opens that review item; the footer opens the **Pending** page. **Distinct from Uncategorised review**: that tile is about rows with no category and rule suggestions, this one is the assistant's open questions. |
| **Renewal timeline** | `renewal_timeline` | W / F | 8×4 | A dot-plot of the next 60 days, one dot per renewal, dot size by amount. `extra.total` heads it. Hovering a dot names the renewal and its date; clicking opens the occurrence. **Leaves only** — a category node holding children is not a renewal. |
| **Untracked charges** | `untracked_charges` | S / W | 4×3 | Recurring charges the ledger does not know about, monthly and yearly estimates. Each row offers **Track this** — one click creates the item. Until then nothing is written. |
| **People** | `people_roster` | C / S / T / F | 3×3 | Compact shows the rollup and the top two or three people; Standard and Tall list every person with outstanding, direction (`owes you` / `you owe`) and settled state. Rows carry a **settle up** action and open the person. **Views: Rollup / Roster.** |
| **Consumables** | `consumables` | S / W / T / F | 4×3 | Compact and Wide show the annualised cost at the pace so far; Tall and Full show a grid of name, quantity, total, and cost per use, day and year. Activating a row opens the consumable. **Views: Rates / Grid.** |
| **Predicted income** | `predicted_income` | S / W / T | 4×3 | Next month's expected income as the figure, with the sources listed under it at Tall. Each source row opens the item that produces it. |
| **Net worth** | `net_worth` | C / S / W | 3×3 | Value, delta since the last reading, mini series. Where a snapshot is missing, the series simply starts later — no interpolation, no zero-filling. Accounts in another currency are **flagged in `extra.foreign`, never summed in**. |
| **Accounts** | `accounts_overview` | T / F | 6×4 | One row per account: name, masked number, balance, balance-as-of and transaction count; the figure is net worth. Foreign-currency accounts are listed and flagged, never summed. Clicking opens the account popout. |
| **Budget pace** | `budget_pace` | S / W | 4×3 | Per-category on-track / over, as a list. **No chart** — pace is a judgement, not a curve. Each row opens that category's budget popout. |

### 6.2 Depth — the analysis canvas

| Widget | Hook | Bands | Floor | What it shows, and what you can do |
|---|---|---|---|---|
| **Metric strip** | `metric_strip` | F | 12×3 | Four to six averages side by side, each with its own sparkline, from `extra.metrics` and `extra.months`. Equal columns, no exception. |
| **Record months** | `record_months` | W / F | 8×3 | Best and worst months, months positive, income growth. **Colour by sign, never by rank** — a "best" month that lost money is still red. |
| **P&L trend** | `pl_trend` | S / W / T | 4×4 | A line of net per period. **Interactive:** clicking a point filters a sibling donut or composition on the same canvas. The selected point is marked and `extra.selected` carries it. Clicking empty space clears the filter. This is the one widget that writes to `ctx.peers`. |
| **Category donut** | `category_donut` | S / W | 4×4 | Concentric rings, one per parent category. **Ramp by sign, not `SERIES`** — this is a composition, not a categorical breakdown. Hovering a segment raises it and names it; clicking opens that category. |
| **Month-by-month table** | `month_table` | W / T / F | 8×4 | One row per month: plan in/out/net and actual. A data grid (§5). Each row opens that month in the header. The current month is marked. |
| **Budget vs actual** | `budget_vs_actual` | F | 12×5 | A grouped bullet bar per category: planned track, actual fill, variance. **Considered empty state when no budgets exist** — an explanation, not a blank tile. Rows open the category's budget. |
| **Liquid-balance forecast** | `liquid_forecast` | F | 12×4 | A six-month projection band from `extra.series`, with opening, low, high and a σ band. **The first negative month is marked and labelled** — that is the whole point of the widget. `extra.first_negative` names it. |
| **Spending composition** | `spending_composition` | W / F | 8×4 | A stacked bar over the period, using the `SERIES` categorical ramp. Legend below, in the same order as the stack. Clicking a segment opens that category. |
| **Plan vs actual** | `plan_vs_actual` | S / W | 4×3 | Recurring plan against reconciled actual. Standard shows `Plan in` / `Plan out` / `Plan net`; Wide adds `Actual in` / `Actual out` / `Settled N of M`. Clicking a figure opens the ledger it came from. |
| **Cumulative savings** | `cumulative_savings` | S / W / F | 4×3 | An area chart of running savings across the period, from `extra.series`. |
| **Savings record** | `savings_record` | W / F | 8×3 | Total saved, average, best month, months tracked. |
| **Spend by tag** | `spend_by_tag` | S / W | 4×3 | A tag breakdown, `SERIES` ramp, largest first. Clicking a tag opens every transaction carrying it. |
| **Period summary** | `period_summary` | — | 8×4 | In / Out / Net for the period, with the change against the previous period (`extra`: plan and actual income and expenses, previous-period figures). |
| **Spending calendar** | `spending_calendar` | — | 8×6 | A month of daily spend, with the plan's bills marked on their day. |
| **Daily spend** | `daily_spend` | S / W | 4×3 | A day-resolution bar series with `extra.peak` marked. Hovering a bar shows the date and amount. |
| **Top merchants** | `top_merchants` | S / W / T | 4×3 | The period's largest merchants by spend, with transaction counts. Clicking a row opens the Sheets page filtered to that merchant. Transfer rows are excluded. |
| **Budget report** | `budget_report` | W / F | 8×4 | The full budget-vs-actual detail as a data grid: category, planned, actual, coverage. Rows open the category. |

### 6.3 Assistant, AI and notes

| Widget | Hook | Bands | Floor | What it shows, and what you can do |
|---|---|---|---|---|
| **AI chat** | `ai_chat` | S / W / T | 8×8 | The assistant's home, and the same component as the side drawer: tabs for **Chat** (rendered markdown, a plain-language list of what the agent did, Thinking, changes waiting for approval, Stop), **Tasks** (ready-made jobs), **Changes** (what the assistant changed, undo for 24 hours) and **Tools** (what it may read and change). The composer carries the mode (read-only / ask first / auto) and model. From 17 columns wide an **At a glance** column sits beside the chat. With no provider configured the input stays visible but disabled and says what Settings needs — never an error. |
| **Insight digest** | `ai_insight` | S / W / T | 4×3 | Three facts worth a look: the category that moved most against the previous period, a merchant that is new this period, and the budget that slipped furthest. Each row opens its category or merchant; **Explain** sends the facts to chat for narration. Empty reads `nothing unusual this period`. |
| **Anomaly watch** | `ai_anomalies` | S / W / T | 4×3 | Charges that look unlike the user's history: a duplicate within a few days, a subscription price jump of 20% or more, an unusually large payment. Each row opens the transaction; **Explain** sends the list to chat. Colour by sign, never by alarm alone. |
| **Goal coach** | `ai_goal_coach` | S / W / T | 4×3 | Every goal with saved, target, projected date and monthly contribution; the note counts those off track. **Coach me** sends the projections to chat for the one change that would bring them forward. Each row opens the goal. |
| **Renewal advisor** | `ai_renewal_advisor` | W / F | 8×4 | The next 60 days of renewals with their total, and a flag where two subscriptions overlap in one category. **Advise** sends the list to chat. Each row opens the occurrence. |
| **Ask this canvas** | `ai_canvas` | S / W / T | 4×3 | Three starter questions and the number of tiles in view. Choosing one opens the chat with the placed tiles' ids as context (`assistant.chat.send(..., context=...)`), so the answer is about this canvas, not the whole ledger. |
| **Tile builder** | `ai_tile_builder` | T / F | 6×4 | The custom tiles already built, each opening its definition. **Build a tile** opens chat; the assistant validates and saves a declarative tile through `create_custom_tile`. Empty reads `describe a metric to build one`. |
| **Notepad** | `notepad` | S / W / T / F | 4×4 | A tabbed notes surface. A 32px tab strip at the top lists the `Note` titles in their stored order, with a `+` at the end; the active tab has a `PRIMARY` underline. The body is a markdown editor with a **Preview** toggle, so bold, italics, lists and code render. Double-click a tab to rename it; right-click offers Delete, **with a confirmation** naming the tab. The assistant may create and append tabs (`create_note`, `append_to_note`), never delete them. |
| **Text** | `text_tile` | S / W / T / F | 3×2 | A free markdown block. Double-click the body (or use *Edit* in the header) to edit; `Ctrl+Enter` saves, `Escape` reverts, and `Enter` inserts a line break. Empty shows `Double-click to write.` The text is stored in the placed tile's `config.text`, so it belongs to that canvas position, not the ledger; there is no data binding and no store write beyond the canvas layout. |

The chat, notepad and text tiles are the three canvases that accept input; their *data*
still comes from pure hooks, so the cache and the "no competing figure" rule hold. The six AI tiles are
read-only: their action opens the chat popout with the tile's facts as context, and no
provider is called while the canvas renders. Editing a note or sending a message goes
through the store and `assistant/chat.py`, never by calling a provider or writing a table
from the UI. Every AI write is audited by the backend (`BACKEND.md` §10.13), and the
assistant may add plan expenses through `add_expense` when `Settings.ai_writes` is on.

### 6.4 Records — imports, rules and audit

| Widget | Hook | Bands | Floor | What it shows, and what you can do |
|---|---|---|---|---|
| **Import history** | `import_history` | T / F | 6×4 | The last imports (default 10): file, type, account, new, duplicates and when, with failures named. The figure is the number of imports; the note counts failures. Clicking a row opens that import's detail. Empty reads `No imports yet.` |
| **Categorisation rules** | `rules_overview` | T / F | 6×4 | Rules in priority order: name or pattern, category, match type, hit count, and an `off` marker. The figure is the active count. Clicking a row opens the rule popout. Empty reads `No rules yet.` |
| **Audit log** | `audit_log` | T / F | 6×4 | The append-only record, newest first: the action, the actor (`You`, `AI`, `MCP`) and the target. Activating a row opens the entry's detail popout. A filter chip narrows to one actor. Empty reads `No changes logged yet.` |

### 6.5 What a `reference` opens

One surface per kind, and the frontend must not invent a second path to any of them.

| Kind | Opens |
|---|---|
| `item` | The item's popout — name, amount, recurrence, category, tags, note, sharing. |
| `person` | The person's popout — contact details, outstanding, settle-up. |
| `consumable` | The consumable's popout — quantity, per-use amount, purchase date. |
| `category` | The budget popout for that category. |
| `month` | The header's period retargets to that month. Not a popout — a navigation. |
| `goal` | The goal's projection popout. |
| `charge` | The untracked-charge popout, offering **Track this**. |
| `suggestion` | The rule-suggestion popout, offering **Accept**. |
| `review` | The review item, offering its suggested category, the options, **Accept**, **Skip** and **Make a rule**. |
| `import` | That import record in the import history, with the file name, time and error. |
| `chat` | The chat popout, scrolled to that turn. |
| `note` | The notepad tile, with that tab active. |
| `audit` | The audit entry's detail popout. |
| `account` | The account popout — name, kind, masked number, currency, balance and as-of. |
| `merchant` | The Sheets page filtered to that merchant. |
| `transaction` | The transaction popout — date, amount, description, merchant, account, category, note. |
| `rule` | The rule popout — pattern, match type, category, priority, active, hit count. |
| `tile` | The custom tile's definition popout — title, kind, query, column names, unit; the user may edit or delete it. |
| `slice` | Filters the siblings that asked for it (donut ↔ trend). |
| `period` | Retargets the header period. |

### 6.6 The tile index

All 52 tiles, in menu order within each home. The P&L, Goals, People and Consumables merges are applied. `●` marks a
same-data merge candidate, `○` an arguable one; they are recorded so the decision can be
made later without re-reading the catalogue.

| Tile | Hook | Menu category | Home | Merge candidate |
|---|---|---|---|---|
| Hero P&L | `hero_pl` | Cash flow | Glance | |
| Period summary | `period_summary` | Cash flow | Glance | |
| Incoming ledger | `incoming_ledger` | Cash flow | Glance | |
| Outgoing ledger | `outgoing_ledger` | Cash flow | Glance | |
| Spent | `spent` | Cash flow | Glance | |
| Gained | `gained` | Cash flow | Glance | |
| Weekly P&L | `weekly_pl` | Cash flow | Glance | ○ → P&L trend |
| Due soon / overdue | `due_soon` | Bills & subscriptions | Glance | |
| Upcoming expenses | `upcoming_expenses` | Bills & subscriptions | Glance | |
| Goals | `savings_goals` | Savings & net worth | Glance | |
| Cost summary | `cost_summary` | Bills & subscriptions | Glance | ● → Subscription list |
| Bills calendar | `bills_calendar` | Bills & subscriptions | Glance | |
| Subscription list | `subscription_list` | Bills & subscriptions | Glance | |
| Recent transactions | `transactions_recent` | Cash flow | Glance | |
| Uncategorised review | `uncategorised_review` | Review | Glance | |
| Pending categorisation | `pending_categorisation` | Review | Glance | |
| Renewal timeline | `renewal_timeline` | Bills & subscriptions | Glance | |
| Untracked charges | `untracked_charges` | Bills & subscriptions | Glance | |
| People | `people_roster` | People & shared | Glance | |
| Consumables | `consumables` | People & shared | Glance | |
| Predicted income | `predicted_income` | Cash flow | Glance | |
| Spending calendar | `spending_calendar` | Spending | Glance | |
| Net worth | `net_worth` | Savings & net worth | Glance | |
| Accounts | `accounts_overview` | Savings & net worth | Glance | |
| Budget pace | `budget_pace` | Budgets | Glance | ● → Budget group |
| Metric strip | `metric_strip` | Insights | Depth | |
| Record months | `record_months` | Insights | Depth | |
| P&L trend | `pl_trend` | Insights | Depth | ○ merge target |
| Category donut | `category_donut` | Spending | Depth | ● → Composition |
| Month-by-month table | `month_table` | Cash flow | Depth | ○ merge target |
| Budget vs actual | `budget_vs_actual` | Budgets | Depth | ● → Budget group |
| Liquid-balance forecast | `liquid_forecast` | Savings & net worth | Depth | |
| Spending composition | `spending_composition` | Spending | Depth | ● → Composition |
| Plan vs actual | `plan_vs_actual` | Cash flow | Depth | ○ → Month table |
| Cumulative savings | `cumulative_savings` | Savings & net worth | Depth | |
| Savings record | `savings_record` | Savings & net worth | Depth | |
| Spend by tag | `spend_by_tag` | Spending | Depth | |
| Daily spend | `daily_spend` | Spending | Depth | |
| Top merchants | `top_merchants` | Spending | Depth | |
| Budget report | `budget_report` | Budgets | Depth | ● → Budget group |
| AI chat | `ai_chat` | Assistant | Assistant | |
| Insight digest | `ai_insight` | Assistant | Assistant | |
| Anomaly watch | `ai_anomalies` | Assistant | Assistant | |
| Goal coach | `ai_goal_coach` | Assistant | Assistant | |
| Renewal advisor | `ai_renewal_advisor` | Assistant | Assistant | |
| Ask this canvas | `ai_canvas` | Assistant | Assistant | |
| Tile builder | `ai_tile_builder` | Assistant | Assistant | |
| Notepad | `notepad` | Notes & system | Assistant | |
| Text | `text_tile` | Notes & system | Assistant | |
| Import history | `import_history` | Notes & system | Records | |
| Categorisation rules | `rules_overview` | Review | Records | |
| Audit log | `audit_log` | Notes & system | Records | |

---

## 7. Keyboard

| Keys | Result |
|---|---|
| `Ctrl+K` | Command palette |
| `Ctrl+F` | Search, across all canvases |
| `Ctrl+E` | Toggle edit mode |
| `Ctrl+.` | Open the notifications popout from the bell |
| `Ctrl+Shift+C` | Open the assistant chat |
| `Ctrl+I` | Open the import popout |
| `↑ ↓ ← →` | Move the focused tile one cell (edit mode) |
| `Shift` + arrows | Resize the focused tile (edit mode) |
| `Tab` / `Shift+Tab` | Next / previous field. **A ledger row tabs straight into its amount.** |
| `Enter` | Activate: open the focused row, commit a field |
| `Escape` | Close the popout; else clear the filter; else exit edit mode. In that order. |
| `Delete` | Delete the selected rows — **with a confirmation** |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo a grid edit |

Non-negotiables:

- **Focus is always visible.** Every custom-painted surface draws its own 2px `FOCUS` ring.
- **Every mouse action has a keyboard equivalent** (§31). A tile you can drag you can also
  move with arrows; a row you can click you can `Tab` to and `Enter`.
- **`Escape` unwinds one layer at a time.** Closing three things at once is a trap.

---

## 8. Key states

| State | Behaviour |
|---|---|
| **First run** | One canvas named **Dashboard**, seeded with the default Glance widgets, plus Settings. If there is no data, **one teaching block**, and tiles that have nothing to show read **No data**. |
| **No data at all** | Tiles keep their places and read **No data**; the teaching block explains what to import. |
| **One data point** | Show the number, suppress the series. A single point is a fact, not a trend. |
| **Resize below floor** | Snap back, 120ms ease-out. No dialog, no error, no explanation. |
| **Narrow window** | The fixed 40px grid shows fewer dots; tile positions and sizes are unchanged, and widening reveals more dots to the right. |
| **Last canvas** | Delete is disabled, with the reason in the menu item itself. |
| **Corrupt or missing layout** | Seed a default canvas and post one note. Never open blank. |
| **Sync failed** | An explicit *reconnect required* — never a silent "no new transactions". |
| **Store busy** | *Another window has it open.* Read-only for now; nothing is written and nothing is moved. |
| **Import partly parsed** | `412 read, 7 skipped`, counted and shown. Never silent. |
| **Money is empty** | `—`, never `$0.00`. A zero is a fact; an em dash is an absence. |
| **Nothing to alert** | The bell stays; its badge is absent, not `0`. The popout says `Nothing needs attention.` |
| **Chat with no provider** | The input is disabled and says what Settings needs — never a send that fails. |
| **Chat with no history** | The tile invites a question; it is not a *No data* tile. |
| **Empty notepad** | One blank tab titled `Untitled`; the tile never disappears. |
| **Empty audit log** | `No changes logged yet.` — a considered empty state, not *No data*. |
| **Empty text tile** | `Double-click to write.` — the tile stays; it is never hidden. |
| **No accounts** | Account selectors are hidden; bank tiles read **No data**. |
| **Account removed** | A tile scoped to it falls back to `Total`, writes that config, and posts one note. |

---

## 9. Accessibility

- **AA on every pairing**, verified against the tokens rather than by eye. `text-helper`,
  `text-error` and `link-primary` clear 4.5:1 on `background`, `layer-01` and `layer-02`.
  **On `layer-03` they do not** — keep that text off the third layer.
- **Sign is colour *and* a glyph.** `+$42.00` / `−$42.00`. No state is carried by hue alone,
  which is also why status is always a colour *and* a word.
- **Focus rings on every custom-painted surface** — exactly the places Qt will not draw one.
- **Hit targets are at least 32px** in any direction, even when the ink is smaller.
- **Nothing is mouse-only.** The palette and search are the keyboard path to everything.
- **Copy follows the system:** sentence case, the reader as *you*, actions led by a verb,
  numerals, no exclamation marks or emoji, and errors that say what happened and what to do
  next (`design-doc.md` §30).

---

## 10. Decisions closed before build

The four questions left open in the previous draft are decided. Do not reopen them without
recording a reason here.

| Question | Decision |
|---|---|
| **How a filter is shown and cleared** | A filter is a **selection stored on the source tile's in-memory config** (`config.selected`), not a global filter engine. The header mirrors the one active selection as a chip (`Filtered: June 2026 ×`); `×` clears that tile's selection and re-runs it, and `Escape` clears it after any open popout. There is no separate filter bar. Selections are session-only: switching canvases clears them, and they are not written to the store. |
| **Tray: bar or panel** | A fixed **96px bottom bar** in edit mode, collapsible with a chevron. Category headings scroll horizontally; a search field sits at the left. It is not a floating panel. |
| **Exact empty states** | The backend owns the copy. `rows=[]` with a `note` renders that note; `WidgetData.is_empty` renders **No data**; a real `0` renders as a figure. The frontend writes no per-tile empty prose, so copy changes never need a UI release. |
| **Pending page composition** | A page with **two panes**: a 360px queue list and an item editor beside it (§11.4). Not a dialog, not a single list. |

---

## 11. Surfaces

Every backend capability has a surface. All of them are popouts or pages in the same
chrome: no second app, no menubar, no modal settings. Each table names the backend entry
point so the builder never has to guess how a control is wired.

### 11.1 Assistant chat

| | |
|---|---|
| **Entry** | Chat tile header, `Ctrl+Shift+C`, palette → *Open assistant*. |
| **Surface** | Right-anchored popout, 560px wide, 24px from top/bottom/right, `RADIUS_LARGE`, `SHADOW_OVERLAY`. Non-blocking: the canvas stays visible. |
| **Header** | *Assistant*; provider and model in `label-01` with a status word (`Configured`, `No key`, `Error`); overflow: *Clear history*, *Assistant settings*; `×`. |
| **Transcript** | The stored history, oldest at top: `assistant.chat.load_history(limit=60)` with *Load earlier* when the store holds more. User turns sit on `BG_SOFT`; assistant turns render raw markdown (bold, italics, lists, code, links). |
| **Tools** | One collapsed row per round: *Used 2 tools · get_finance_context, query_sql*. Expanding shows each call, its arguments and its result as mono JSON; errors are marked with colour **and** the word *error*. |
| **Thinking** | A collapsed *Thinking* disclosure on each assistant turn, reading `ChatMessage.thinking`; never open by default. |
| **Composer** | 3 rows growing to 8. `Enter` sends, `Shift+Enter` inserts a newline. Disabled with no provider, with the reason and an *Open assistant settings* link. While a call runs: a spinner and *Waiting for the assistant…*; the composer stays disabled. |
| **Errors** | An inline assistant block: `The provider returned: …`, with *Retry*. The draft is kept. |
| **Clear** | A confirmation popout from the overflow: *Clear the assistant history?* — *Clear* / *Cancel*. Not a modal. |
| **Keyboard** | `Ctrl+Shift+C` opens; `Escape` closes; `Tab` reaches transcript tool rows and Thinking disclosures. No provider is called by the UI; every send goes through `assistant.chat.send`. |

### 11.2 Import and inbox

| | |
|---|---|
| **Entry** | `Ctrl+I`; palette → *Import statements*; Sheets page *Import*; dropping files anywhere on the window. |
| **Surface** | Import popout, 720×560: drop zone (160px), a file queue, then actions. |
| **Drop zone** | Accepts `.csv .txt .ofx .qfx .xml .pdf`; drag-over highlight and a sentence naming the formats. The empty state says `Drop a statement here, or choose files.` |
| **Queue** | One 56px row per file: name, size, account select (*Auto-detect* + accounts), status (*Waiting*, *Importing*, *Imported*, *Failed: reason*). Remove a row before import with `×`. |
| **Import** | Primary *Import N files*. Dropped files are copied into `data/statements/inbox/` first, then read with `engine.intake.import_path`; originals are untouched. |
| **Result** | A summary block: `412 read · 7 skipped · 2 duplicates`, warnings as rows, and *Open import history*. A failed file remains in the inbox with its reason and a *Retry*. |
| **Watch folder** | The inbox path (copyable), *Scan now* (`scan_inbox`), the interval from Settings, and the last scan time. |
| **History** | A table popout: date · file · type · account · new · duplicates · status. Filters: All / Failed. A row opens its detail: counts, warnings, error, file name. `ImportRecord` is the source; there is no row-level history. |
| **States** | Empty queue; importing (per-row progress); partial success (summary names both); failure (row red with a word, not colour alone). |
| **Keyboard** | `Ctrl+O` adds files, `Enter` imports, `Escape` closes; the drop zone is focusable. |

### 11.3 Settings

| | |
|---|---|
| **Entry** | Rail **Settings**, palette → *Settings*. |
| **Surface** | Popout 760×640: a 200px section list on the left, a scrolling pane on the right. Changes apply immediately; a 2s *Saved* toast confirms. `Escape` closes. No OK/Cancel. |
| **Fields** | 32px controls, label above, helper text below, validation inline. Text fields save on blur and Enter; toggles save at once. Secrets are write-only: a masked placeholder, *Replace* and *Remove*, never a value in the DOM. |
| **Notes** | `store.notes` appears under General as a dated list; each note is read-only. |

| Section | Contents | Backend |
|---|---|---|
| **General** | Currency (disabled after any account or transaction exists, with the reason), default lens, animations, notes. | `Settings`, `store.notes` |
| **Accounts** | Account rows: name, kind, currency, balance, masked number, provider. *Add account* (name, kind, currency, opening balance), edit, archive. | `store.accounts` |
| **Feeds** | Redbark only: enabled, API key (masked; Replace/Remove), include pending, poll minutes, *Sync now*, last sync result, reconnect-required state. | `run_sync`, `Secrets.feed_redbark` |
| **Assistant** | Provider, model, effort, base URL, key (masked) with *Test key*, status line, *What the assistant may change* (Read-only / Ask first / Auto), *Allow full SQL queries* toggle, review threshold (0–100%), *Edit profile*. With **Ollama**, the key fields are hidden, a *List models* action reads `/api/tags`, and a base URL with or without `/v1` is accepted. | `llm.factory.resolve/provider_status/test_key/list_models`, `Settings.ai_*` |
| **Categorisation** | *Classify pending now* (needs a provider), *Find transfers* (§11.5), rule count with a link to Records, transfer-detection explanation. | `engine.classify`, `engine.transfers` |
| **Data** | Inbox path and interval, *Scan now*, *Export all*, exports folder, *Import history*, backups/revisions, *Export JSON*, *Migrate from AFM* (§11.9). | `intake`, `exports`, `store.revisions/restore/export_json`, `migrate_afm` |
| **Devices** | Tailscale state with the install/connect explanation, *Sync layouts on this tailnet*, listen port and address, device name, *Show key* / *Rotate key* with copy, *Use another device's key*, the tailnet peer list with each peer's *Sync*, *Sync with every device*, and the last result. The key is write-only until *Show key* is pressed; it is never part of bootstrap. | `layout_sync`, `Settings.layout_sync_*`, `Secrets.layout_sync` |
| **Integrations** | HTTP API endpoint and copyable start command, PIN state, MCP copyable command. No keys. | `httpapi`, `mcp_server`, `Secrets.app_pin_hash` |
| **Security** | Secrets present (names only, never values), *Clear all secrets* with confirmation, PIN set/change/remove. | `Secrets` |
| **About** | Version, data directory (copyable), the documents. | `paths` |

### 11.4 Pending page

| | |
|---|---|
| **Entry** | Rail **Pending**, bell popout *Go to Pending*, Pending categorisation tile footer. |
| **Layout** | A page, not a canvas: 60px page header (*Pending*), a 48px toolbar, then two panes. Queue 360px; editor fills the rest. |
| **Toolbar** | Count (`12 waiting`), filter chips (*All*, *AI unsure*, *AI error*, *No AI*, *No suggestion*), search by merchant, *Accept all suggestions*. |
| **Queue** | 72px rows: merchant or description, amount, date, reason chip, suggested category. Selected row on `BG_SELECTED`. `J`/`K` move; the editor follows. |
| **Editor** | The question as the heading; transaction date, amount, account, merchant; the suggestion button (*Use “Groceries” · 92%*) when there is one; a searchable category picker; *What was this?* note field; actions **Assign**, **Skip**, **Make a rule**. |
| **Make a rule** | Defaults to a `merchant` rule for the row's merchant, previews `COLES → Groceries`, and offers *Apply to history* (checked by default). Calls `review.resolve(..., make_rule=True)`. |
| **Bulk** | Checkboxes plus *Accept all suggestions*: resolves every row that has a suggestion, reports the count, and leaves suggestion-less rows. Confirm with a popout naming the count. |
| **States** | Resolving removes the row with the 120ms ease and selects the next. Empty: `Nothing to assign. New ambiguous transactions appear here.` Filters with no matches: `No items match this filter.` |
| **Keyboard** | `J`/`K` move, `Enter` assign, `A` accept suggestion, `S` skip, `R` make a rule, `Escape` returns to the queue. |

### 11.5 Transfers

| | |
|---|---|
| **Entry** | Settings → Categorisation *Find transfers*; palette → *Find transfers*. |
| **Surface** | Popout 720×560. Detection runs on open, never automatically on import. |
| **List** | Date · From · To · Amount, with a checkbox per pair. A pair touching a row whose category is `user` or `rule` is shown disabled with the reason *keeps its category*. |
| **Summary** | `N pairs · $X`; *Select all*. |
| **Action** | *File selected* → confirmation popout: *File N transfers? They will be excluded from spending and income.* → `engine.transfers.apply_transfers`. |
| **After** | Filed rows show a `Transfers` chip; toast `N filed`; *View in audit*. Undo is the History revision, linked there. |
| **States** | Scanning spinner; empty `No transfers found.`; partial (skipped protected pairs are named). |

### 11.6 SQL console

| | |
|---|---|
| **Entry** | Palette → *SQL console*; Settings → Data *Open SQL console*. |
| **Surface** | Popout 900×640: schema rail 220px, editor, results, status bar. |
| **Schema** | Tables from `query.SCHEMA_DOC`, collapsible to columns; clicking a name inserts it at the caret. |
| **Editor** | Mono, 8 rows, `Ctrl+Enter` runs. One SELECT/WITH; the backend's read-only badge is always visible. |
| **Results** | A data grid: sticky header, 34px rows, numbers right-aligned, `NULL` as `—`, `+N more` when the limit is reached. Status: `42 rows · 12ms · limit 200`. |
| **Actions** | *Copy CSV*, *Copy JSON*, limit selector (50/200/1000). History: last 20 statements, session-only. |
| **Errors** | An inline banner under the editor with the message and position; the previous results stay visible. |
| **Keyboard** | `Ctrl+Enter` run, `Escape` close, `Tab` in the editor inserts indentation. |

### 11.7 Exports and profile

| | |
|---|---|
| **Entries** | Settings → Data *Export all*; Settings → Assistant *Edit profile*. |
| **Export** | A progress popout while `export_all` runs, then the list of written files with *Open folder* (reveal). Regenerating is safe; no overwrite prompt. |
| **Profile** | Popout 560×480: a markdown editor with *Preview*, *Save*, and a dirty-close prompt (*Discard changes?* / *Keep editing*). The file is `data/profile.md`, the one the assistant reads. |

### 11.8 Integrations and PIN

| | |
|---|---|
| **Entry** | Settings → Integrations and Security. |
| **HTTP API** | Status card: endpoint `http://127.0.0.1:8000`, copyable `python -m finance_tool.httpapi`, PIN state, and the sentence that it is loopback-only and read-only. The app does not start or supervise it. |
| **Assistant bridge** | Endpoint `http://127.0.0.1:8765`, copyable `python -m finance_tool.assistant_api`, and a sentence: *lets another assistant read the ledger or ask the finance assistant; requires the PIN and always honours the write switch.* No key display. |
| **MCP** | Copyable `python -m finance_tool.mcp_server`, note that it is stdio and that `ask_finance_assistant` delegates to the finance assistant. No key display. |
| **PIN** | 4–12 digits, entered twice, validated; changing requires the current PIN; removing asks for confirmation. Only `hash_pin(pin)` is stored; the value is never displayed. The API's login is out-of-app. |

### 11.9 Onboarding and migration

| | |
|---|---|
| **First run** | The Dashboard canvas carries one teaching block — not a wizard, not a modal — with *Add an account*, *Import a statement*, *Connect a feed*, *Ask the assistant*, *Migrate from AI Finance Manager*. Dismissing it writes `Settings.onboarded = true`; palette → *Show welcome* brings it back. |
| **Detection** | If `../AI Finance Manager/data/finance.db` exists, a banner offers *Migrate*. Nothing runs automatically. |
| **Migration popout** | Source path (pre-filled, chosen with a file picker), destination read-only (`data/`), *Dry run*, then counts and sums, warnings, and any `problems` that would refuse the run. *Run migration* is disabled while problems exist; *Replace existing store* reveals the force checkbox. |
| **Result** | Counts, skipped rows, backup path, warnings, *Open data folder*. A refusal is shown verbatim; the app never claims success it did not verify. |

### 11.10 Busy, error and progress conventions

- **Work that can block** — imports, sync, classification, provider calls, export, migration — runs on a worker and reports progress in the surface that started it. Controls that would start a second run are disabled, not hidden.
- **Errors stay where the action was**: an inline banner with what happened and what to do, never a traceback, never a toast that disappears before it is read.
- **Toasts** are only for a completed, reversible action (`Saved`, `3 filed`); they never carry an error.
- **The store is never written from a worker thread.** A worker opens its own store, saves, closes, and the UI reloads.
- **No spinner without a word.** A busy surface says what it is doing (`Importing 2 of 3`, `Waiting for the assistant…`).

---

### Documents page

Rail and palette entry *Documents*. A list of kept files with search, a category filter and
*Add files* (or drop onto the page); each row has Ask AI, Edit and Delete, and says when it has
expired or expires within 30 days. Delete moves to a bin (30 days, Restore or *Delete for good*).
The chat composer has an attach button (this computer, or a kept document) and accepts drop and
paste; a sent file can be kept from its chip.

---

## 12. Custom tiles

All six former AI candidates are now in the catalogue (§6.3). The Tile builder is the one
that can create new tiles, and this is what it creates.

A **custom tile** is declarative data, not code:

| Field | Meaning |
|---|---|
| `title` | The tile's name. |
| `kind` | `metric`, `series` or `table`. |
| `sql` | One read-only `SELECT` or `WITH`. |
| `value_column`, `label_column`, `x_column`, `y_column` | Which result columns to use; empty means "first suitable". |
| `unit` | An optional suffix (`%`, `days`, a currency). |

The assistant drafts one through `create_custom_tile`; the backend validates it by running
it on the same `mode=ro` connection and authorizer as the SQL console, and only then saves
it and writes an audit entry. It may add a definition but never delete one — deletion is
the user's. `tiles.run_tile` executes the saved query and returns the ordinary `WidgetData`
shape, so the tile grammar, bands and empty states apply unchanged.

Custom tiles appear in the tile menu under **Assistant**, can be placed on any canvas, and
are cached on `(tile id, tile.updated_at, store.version)`. They are never hooks: a hook is
pure and code-shipped, while a custom tile is user data and I/O. The boundary is deliberate
— the model writes a query and column names, never Python, and a broken query is a tile
that says why rather than a store that fails.

---

## Appendix A — Surface map

Every entry point, what it opens, and whether it is a page or a popout. No surface is
reachable only by mouse.

| Entry | Opens | Kind |
|---|---|---|
| Rail canvas | That canvas | Page |
| Rail **Spreadsheets** | Sheets page (all transactions) | Page |
| Rail **Pending** | Pending page (§11.4) | Page |
| Rail **Settings** | Settings popout (§11.3) | Popout |
| Notification bell / `Ctrl+.` | Notifications popout (§2.4) | Popout |
| `Ctrl+K` / `Ctrl+F` | Command palette / search (§2.3) | Popout |
| `Ctrl+Shift+C` / chat tile | Assistant chat (§11.1) | Popout |
| `Ctrl+I` / Sheets **Import** / file drop | Import popout (§11.2) | Popout |
| Settings → Categorisation **Find transfers** | Transfers popout (§11.5) | Popout |
| Palette **SQL console** / Settings → Data | SQL console (§11.6) | Popout |
| Settings → Assistant **Edit profile** | Profile editor (§11.7) | Popout |
| Settings → Data **Export all** | Export progress and results (§11.7) | Popout |
| Settings → Data **Migrate** / welcome banner | Migration popout (§11.9) | Popout |
| Any row `reference` | The surface named in §6.5 | Popout |
| Delete, or review confirmation | Confirmation dialog | Modal |

---

## Appendix B — Component inventory

Build these once and reuse them. Every component has **rest, hover, focus, disabled and
error** states; focus is the 2px ring; no state is carried by colour alone. Values are token
names resolved by the theme, not re-specified here.

| Component | Spec | Notes |
|---|---|---|
| **Button** | 32px high, `RADIUS_MEDIUM`, horizontal padding `spacing-04`. Variants: primary, secondary, ghost, danger. | Disabled carries a reason in its tooltip. One primary action per surface. |
| **Icon button** | 32×32 target, 16px vector icon, square. | Used for close, overflow, step, remove. |
| **Field** | Label above, 32px control, helper below, error below that. | Error replaces helper, keeps the row height. |
| **Textarea** | 3–8 rows, mono only for SQL and code. | `Shift+Enter` newline where `Enter` commits. |
| **Select** | 32px, native popup or custom list; type-ahead on categories and accounts. | The tile header variant is 24px and borderless until hover. |
| **View switcher** | 20px text-only select with a chevron, showing the current view. | Only on merged tiles (§4.8); writes `config.view`, never data. |
| **Checkbox / toggle** | 32px target; toggle for immediate settings, checkbox for multi-select. | Label is the hit target. |
| **Slider** | Threshold and percentage fields, current value always printed. | Keyboard steps of 1; PageUp/PageDown of 10. |
| **Chip** | `RADIUS_FULL`, `label-01`, 4px horizontal padding. | Filter chips carry `×`; status chips carry colour **and** a word. |
| **Tabs** | 32px strip, active underline; arrow keys move. | Notepad and chat use them. |
| **Table** | §5 grammar: sticky header, 34/26px rows, one stretch column. | Sorting is view state; activation opens `reference`. |
| **Popout** | Anchored, non-blocking, `RADIUS_LARGE`, shadow; moves focus in; `Escape` closes. | The only elevated surface. |
| **Confirmation dialog** | Modal, names the action and the rows, one primary and one cancel. | Reserved for delete and review confirmation only. |
| **Toast** | Bottom-right, 4s, one line, no actions. | Only for completed reversible actions. |
| **Banner** | Inline, full width of its surface, one sentence plus a link or button. | Errors, first-run, reconnect, migration. |
| **Empty state** | `No data` or the hook's `note`; optional one action. | Never a blank frame. |
| **Progress** | Determinate bar with `N of M`, or an indeterminate spinner **plus a word**. | Never a spinner alone. |
| **Markdown view** | Bold, italics, lists, code blocks, links, paragraphs. | Used by chat, notes, profile, summaries. |
| **Chart surface** | Hand-painted against the token set; series ramp and grid tokens only. | No charting library, no default palette. |

---

## Appendix C — Design inputs (not decided here)

This document **does not choose** colours, typefaces, icon assets, radii, spacing values or
motion curves. Those are inputs owned by the existing design system, recorded in
`design-doc.md` §30 and consumed through the theme module the frontend build provides. Where
this document names a token (`BG_CARD`, `TEXT_MUTED`, `RADIUS_MEDIUM`, `label-01`,
`heading-04`, `SHADOW_OVERLAY`, `SERIES`, `GRID`), it is referring to that system, not
defining it.

Two consequences for the builder:

- Do not fork a palette, a second type scale, or an icon set. If a token is missing, add it
  to the theme module so every surface gets it, rather than hard-coding a value in a widget.
- Screenshots and golden tests are compared against the theme, not against values in this
  document; a theme change is not a spec change.

Layout geometry (columns, row units, gaps, margins, hit targets) is functional and is
specified here, because it determines what fits. Visual identity is not.

---

## Appendix D — State, data and threading

**One store, one writer.** The UI holds one `Store` for the window. Reads go through a
`StoreView`; writes go through `Store` mutators and one `save()`. Save is debounced 250ms
after the last mutation, and every mutator bumps `store.version`, which invalidates the hook
cache exactly.

**Before destructive or bulk work**, call `store.revision("before-<action>")`; the backend's
own assistant writes take their `before-ai` revision. Restores and migrations are in
Settings → Data.

**Per-window state**

| State | Lives in | Persisted? |
|---|---|---|
| Lens and anchor | `Settings.lens`, `Settings.anchor` | Yes |
| Active canvas | `Settings.canvas_active` | Yes |
| Tile position and config | `Canvas.widgets` | Yes |
| Tile account and period | that tile's `config` | Yes |
| Canvas selection/filter | tile `config.selected` in memory | No — cleared on canvas switch and restart |
| Layout sync enabled, port, address, device name | `Settings.layout_sync_*` | Yes |
| Layout sync key | `Secrets.layout_sync`; shown only on demand | Yes, encrypted |
| Tailscale state, peer list, last sync result | `bootstrap.layout`, `Settings.layout_sync_last` | Peers are live; last result persists |
| Palette query, SQL history, import queue | UI memory | No |
| Scroll positions | UI memory | No |

**Threading.** SQLite connections are thread-bound. Any work that may block — import, sync,
classification, provider call, export, migration — runs on a worker that opens its own
`Store`, saves, closes, and reports back. The UI never shares its connection with a worker,
and reloads the store when the worker succeeds.

**Errors.** A failed worker returns a sentence, not an exception object. The surface that
started it shows the sentence inline and leaves its input intact.

---

## Appendix E — Backend contract checklist

| Surface | Backend calls |
|---|---|
| Canvas/tile render | `hooks.library.get_hook`, `HookCache.call`, `hooks.scope` (`account`, `include_transfers`, `config_span`) |
| Reference editors | `Store` mutators + `save()`; occurrence API (`set_override`, `mark_paid`, …) |
| Pending | `review.open_items`, `review.resolve`, `review.skip`; `categorise.accept_suggestion` for suggestions |
| Import | `intake.import_path`, `intake.scan_inbox`; `ImportRecord` history |
| Feeds | `sync.run_sync`, `feeds.fetch_redbark`, `Secrets`, `llm.factory.provider_status` |
| Assistant | `assistant.chat.send/load_history/clear`; `assistant.tools` via chat; `build_system(context=...)` |
| AI tiles | their hooks; action opens chat with the tile's rows as context |
| Custom tiles | `tiles.run_tile`; `create_custom_tile` through chat |
| Transfers | `transfers.detect_transfers`, `transfers.apply_transfers` |
| Exports/profile | `exports.export_all`, `ensure_profile`; `paths.PROFILE_PATH` |
| SQL | `query.run_query`, `query.SCHEMA_DOC` |
| Integrations | `httpapi.hash_pin`, `Secrets.app_pin_hash`; command strings for `httpapi`/`assistant_api`/`mcp_server` |
| Devices / layout sync | `layout_sync.tailscale_status`, `/api/layout`, `/api/layout/key`, `/api/layout/sync`, `layout_sync.merge` |
| Migration | `migrate_afm.migrate(dry_run=…)` |
| Settings | `Store.save_settings`, `Secrets` (write-only fields) |

No surface computes a figure, categorises a row or checks a permission itself. If a control
needs data the checklist does not name, the backend gains a function first, then the UI
calls it.

---

## Appendix F — Build order and acceptance

| Phase | Deliverable | Done when |
|---|---|---|
| **0 — Shell** | App entry, theme module, store load, nav rail, header, empty canvas, palette skeleton. | The app opens an existing store, shows canvases and the header, and `tests/test_layering.py` still proves no Qt below `ui/`. |
| **1 — Grid and tiles** | square 40px dot grid, tile cards, bands, drag/resize, edit mode, tile menu, hook cache. | Every catalogue hook renders at one dot or more; a snap moves exactly one dot; a restart restores the layout exactly. |
| **2 — Core tiles** | Glance and Depth catalogues, data grids, empty/No data states, account and period selectors. | All 52 tiles exist; transfers are absent; account/period scoping matches the hooks; a `rows=[]` note renders, never a blank frame. |
| **3 — Editors and chrome** | Reference popouts, inline grid editing, command palette/search, notifications, keyboard map. | Every `reference` kind opens one surface; every mouse action has a keyboard path; focus is always visible. |
| **4 — Review and settings** | Pending page, Settings sections, Import/inbox, transfers. | A review can be assigned, skipped and made into a rule; an import reports read/skipped/duplicates; a transfer can be found and filed; settings apply immediately and secrets never echo. |
| **5 — AI** | Chat popout, six AI tiles, custom tiles and Tile builder, canvas context. | Chat renders markdown and Thinking; no canvas render calls a provider; a custom tile can be created, run, and survives restart; write-gated actions refuse with the reason. |
| **6 — Records and integration** | Import history, rules, audit, SQL console, exports/profile, API/MCP/PIN cards, migration. | SQL is read-only and refuses writes; export writes FY files; PIN sets/removes; a dry run reports problems; a real migration verifies counts and totals. |
| **7 — Hardening** | Accessibility pass, empty/error audit, packaging, performance. | AA on every token pairing; no string without sentence case; 52 tiles render in under the agreed budget; the built app starts from a clean data folder. |

**Performance budget** (reference machine, 20,000 transactions): cold start under 2s; canvas
switch under 100ms with warm hooks; a hook recompute that changes one tile under 50ms;
search under 150ms; a save completes before the next edit can start (debounced 250ms); no
full-store re-read for a tile or settings change.

---

## Appendix G — Manual acceptance script

Run against a copy of a real store before calling the build done.

1. **Cold start** — open a store with data; the Dashboard canvas appears, tiles settle with no flash of empty frames, and the bell shows the pending count.
2. **Period** — step the header back and forward; every tile follows. Change Spent to *Last month* on its tile only; the header and other tiles do not move.
3. **Account** — set Top merchants to one account, then `Total`; the figures change and survive a restart.
4. **Transfers** — a transfer appears in no spending tile, and filing it in the transfers popout leaves both rows and reports the count.
5. **Reference** — activate a ledger row, a transaction row, a category, a merchant, an account and a rule; each opens its one surface.
6. **Pending** — assign by suggestion, assign by picker, skip, and make a rule; the queue shrinks, the bell badge follows, and the audit log records the rule.
7. **Import** — drop a CSV and a PDF; the import summary counts read/skipped/duplicates; the PDF failure is named; the files move to `processed/` only after save.
8. **Assistant** — ask a question; markdown renders, Thinking opens, a write tool is refused with writes off, allowed and audited with writes on.
9. **AI tiles** — Insight digest, Anomaly watch and Goal coach show facts without a provider; their action opens chat with the facts.
10. **Custom tile** — build “count of transactions by month” through the Tile builder; it appears in the menu, renders, and survives restart.
11. **SQL** — run a SELECT; results and timing appear; a `DELETE` is refused with the reason.
12. **Migration** — dry run against a copy; counts match; a forced run makes a backup and leaves the source byte-identical.

---

## Appendix H — Definition of done

- [ ] No module below `ui/` imports Qt; the layering test still passes.
- [ ] All 52 built-in tiles render at floor and at Wide, with a considered empty state.
- [ ] Every interactive element has a focus ring, a keyboard path and a 32px target.
- [ ] No colour-only status; no uppercase label; no exclamation mark; no emoji.
- [ ] Transfers are absent from spending and income; account and period scope match the hooks.
- [ ] No canvas render calls a provider or opens the database directly.
- [ ] Every write goes through the store, saves once, and is visible after restart.
- [ ] The assistant's write gate, audit log and revision behave as specified with the switch off and on.
- [ ] SQL refuses writes, custom tiles refuse invalid queries, and both explain why.
- [ ] A dry-run migration reports the same refusals as a real one; a real one verifies before success.
- [ ] The packaged app starts from an empty data folder and from a migrated one.

---

## Appendix I — Frontend module layout

A suggested split, not a mandate; the dependency rule is the mandate. `ui/` is the only
package that imports PyQt6, and it imports the backend; the backend never imports `ui/`.

```
ui/
  app.py            entry: QApplication, store load, window
  theme.py          the token layer (values come from the design system, §30)
  shell.py          rail, header, bell, palette wiring
  state.py          lens/anchor, selection, worker lifecycle
  canvas/
    board.py        grid, scrolling, dot grid
    tile.py         card, header slots, body, states
    bands.py        band selection and composition dispatch
    drag.py         move/resize/edit mode
    menu.py         categorised tile menu and tray
  tiles/
    registry.py     hook id -> renderer, band table, account/period capability
    metric.py       figure, delta, note
    chart.py        series, bars, donut, calendar, sparkline
    table.py        ledger and data-grid compositions
    chat.py         interactive chat tile
    notes.py        tabbed notepad tile
    custom.py       tiles.run_tile result
  popouts/
    base.py         anchored, focus-trapping, shadow, Escape
    editor.py       item/person/consumable/category/goal/charge/suggestion/review/import/audit/account/merchant/transaction/rule
    chat.py         assistant transcript and composer
    import_.py      drop zone, queue, results, history
    settings.py     sections
    transfers.py    scan, select, file
    sql.py          schema, editor, results
    profile.py      markdown editor and preview
    migration.py    dry run, run, result
  pages/
    sheets.py       all transactions, filters, paging
    pending.py      queue and item editor
  components/
    buttons.py fields.py chips.py table.py toast.py banner.py
    markdown.py progress.py empty.py
```

**Rules**

- A widget module never imports another widget module's internals; shared behaviour moves
  to `components/`.
- A renderer is a pure function of `WidgetData` and the tile's band; it never calls the
  engine or the store.
- `state.py` owns the one `Store` for the window and the worker boundary; no other module
  opens a connection.
- `theme.py` is the only place a visual value lives. A widget asks for a token name.
- Tests for pure helpers (geometry, band choice, markdown, filters, cache keys) run without
  a display; widget tests are a separate optional suite.

---

## Appendix J — Non-goals

The build does not include: a web or cloud app, mobile, multiple users or accounts on one
machine, any bank write or money movement, third-party plugins or downloaded tile code, a
light theme or a second palette, a custom icon set, telemetry, or a background daemon for
the HTTP API/MCP. Custom tiles are queries, never executable extensions.

---

## Appendix K — Redundancy audit

**Redundant** here means two tiles that read the *same underlying records* and differ only
in presentation or band. Related-but-different views are not counted: Uncategorised review
and Pending categorisation answer different questions; Import history and Audit log record
different things; Daily spend and Bills calendar read the bank and the plan respectively.

The Period summary/Net, Goals, People and Consumables merges are already applied. Six
groups remain, and **8 of the 52 tiles are redundant** within them (52 → 44 if all are
merged). These are deliberately left for now:

| Group | Tiles today | One tile would be | Removed |
|---|---|---|---|
| Subscriptions | Cost summary · Subscription list | Subscriptions — Compact total, Tall/Full rows | 1 |
| Budgets | Budget pace · Budget vs actual · Budget report | Budget — Standard pace, Full bars/report | 2 |
| Composition | Category donut · Spending composition | Composition — Standard donut, Wide/Full stack | 1 |
| Accounts | Net worth · Accounts | Net worth — Compact/Standard figure, Tall/Full rows | 1 |
| Upcoming | Due soon / overdue · Upcoming expenses · Renewal timeline | Upcoming — Compact counts, Tall list, Wide timeline | 2 |
| Notes | Notepad · Text | Notes — tabs, with a text tile becoming a tab | 1 |

**Six optional merges** would remove six more tiles (42 → 36), but each trades a distinct
verb for a mode, so they are not counted as redundant:

| Optional | Tiles | Becomes |
|---|---|---|
| Resolution | Weekly P&L · P&L trend | One time series with a resolution band |
| Summary + detail | Plan vs actual · Month-by-month table | Table with a summary header |
| Income + expenditure | Spent · Gained | One In/Out tile with one period selector |
| AI on data | Goal coach · Goals | An *Explain* action on the Goals tile |
| AI on data | Renewal advisor · Upcoming | An *Advise* action on the Upcoming tile |
| Scoped chat | Ask this canvas · AI chat | A canvas-context mode of chat |

Nothing beyond the four applied merges is merged; the build ships all 52 tiles.
