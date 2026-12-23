# Tile redesign: 52 handcrafted tiles, one visual system

## Intent
Every dashboard tile gets its own layout and a smallest and largest size, stays usable and
uncut at every size in between, reflows live while being resized, and looks like its
neighbours. Data and calculations do not change.

**Approach chosen (by the owner): handcrafted per tile.** Rejected: a few generic layout
templates (inconsistent fit per tile), and size limits alone (no new layouts).

## Shared visual rules
- 16px padding, 18px header (name, controls, drag grip) on every tile.
- Body order is always: **headline** (figure or stats) → **main** (rows, table, chart,
  calendar; fills and scrolls by itself) → **footer** (context left, one action right).
- Headline: one line when the tile is short, label-over-figure when it is tall.
- One row style, one table style, one progress bar, one empty state.
- Header selects fold into one options menu when the tile is too narrow for them.
- Only free-text names may be shortened with "…" (full text on hover). Money, labels,
  column heads and buttons never.

## Size limits
Sizes are width × height in grid dots (1 dot = 40px). A largest size is where more room
stops adding anything, often because the data source returns a fixed number of rows.

| Tile | Min | Default | Max | Layout, small → large |
|---|---|---|---|---|
| Hero P&L | 6×4 | 10×4 | 24×10 | net → In/Out/Saved → accounts or trend beside |
| Period summary | 7×4 | 16×4 | 32×7 | three stacked lines → three columns → comparison bars |
| Incoming / Outgoing ledger | 9×5 | 12×7 | 24×18 | total, date·item·amount → paid ticks → tags |
| Weekly P&L | 8×5 | 12×5 | 24×10 | net + bars → in/out totals |
| Plan vs actual | 8×5 | 10×5 | 20×9 | plan/actual table → difference column → settled |
| Month-by-month | 8×6 | 24×7 | 32×12 | month·net → actual → plan in/out → totals |
| Predicted income | 6×4 | 8×5 | 16×12 | figure → sources |
| Gained / Spent | 6×4 | 8×5 / 8×4 | 16×10 | figure → categories with share bars |
| Recent transactions | 9×6 | 12×8 | 32×12 | date·description·amount → category → account |
| Due soon | 6×4 | 6×4 | 16×12 | overdue and due totals → bill list |
| Subscription list | 8×5 | 12×6 | 28×16 | name·amount → status → mark paid |
| Cost summary | 6×4 | 8×4 | 16×10 | per month → count/yearly/owed → top items |
| Renewal timeline | 10×5 | 24×5 | 32×12 | total + timeline → list underneath |
| Untracked charges | 8×5 | 10×5 | 20×10 | total → charges with Track |
| Upcoming expenses | 7×5 | 12×7 | 20×16 | total → dated bills |
| Bills calendar | 8×6 | 16×8 | 28×14 | month grid → amounts → agenda beside |
| Budget pace | 7×5 | 8×6 | 16×14 | on-track count → bars |
| Budget vs actual | 8×5 | 24×6 | 32×16 | bars under names → bars beside names |
| Budget report | 8×5 | 16×6 | 32×16 | category·variance → planned/actual → progress |
| Daily spend | 8×4 | 12×5 | 32×10 | total + bars → average and peak day |
| Spending calendar | 8×6 | 16×8 | 28×14 | heat grid → amounts → biggest days beside |
| Category donut | 7×5 | 10×6 | 20×10 | donut → donut + legend |
| Spending composition | 8×5 | 16×5 | 32×9 | one stacked bar → legend |
| Spend by tag | 6×4 | 8×5 | 16×11 | tags with share bars |
| Top merchants | 6×5 | 8×6 | 16×11 | ranked bars |
| Metric strip | 10×4 | 24×4 | 32×8 | four cells → sparklines |
| Record months / Savings record | 8×4 | 16×4 | 24×6 | 2×2 cells → one row |
| P&L trend | 8×5 | 12×6 | 32×12 | total + line → best and worst |
| Goals | 6×4 | 8×4 | 24×12 | one goal → all goals → table |
| Cumulative savings | 8×4 | 12×5 | 32×12 | figure + area |
| Net worth | 6×4 | 8×5 | 24×12 | figure and change → history |
| Liquid forecast | 10×6 | 24×7 | 32×14 | low/high + band chart → warning |
| Accounts | 8×5 | 12×6 | 24×14 | total → accounts → details |
| People | 7×5 | 8×5 | 20×14 | owed → people with Settle up |
| Consumables | 6×4 | 8×5 | 24×12 | per year → items → cost columns |
| Uncategorised review | 8×3 | 8×3 | 16×10 | count → suggested rules |
| Pending categorisation | 8×5 | 8×6 | 18×10 | waiting count → queue |
| Categorisation rules | 8×5 | 12×7 | 24×13 | pattern·category → match type and hits |
| AI chat | 8×8 | 8×10 | 24×18 | tabs + log + composer → side column from 17 wide (see the assistant redesign) |
| Insight digest | 6×4 | 8×5 | 18×8 | facts with Explain |
| Anomaly watch | 6×4 | 8×5 | 18×11 | charges with reasons |
| Goal coach | 7×4 | 8×6 | 18×11 | goals with Coach me |
| Renewal advisor | 8×5 | 16×6 | 28×12 | total → renewals with Advise |
| Ask this canvas | 6×4 | 8×4 | 16×5 | question buttons |
| Tile builder | 8×4 | 12×5 | 24×11 | custom tiles + Build |
| Notepad | 7×6 | 8×8 | 24×18 | tabbed editor |
| Text | 4×3 | 8×3 | 32×18 | markdown |
| Import history | 8×5 | 12×6 | 24×12 | files → result columns |
| Audit log | 8×5 | 12×7 | 24×16 | filtered changes |
| Custom tile | 6×4 | 8×4 | 24×14 | figure, line or rows |

## Resize behaviour
- Corner drag and Shift+arrows stop at the limits; a badge shows the size and says min/max.
- Content reflows while dragging (no blur).
- A saved tile outside its limits is shown at the limit and neighbours move down; it is
  written back only when the layout is next changed.
- Pushing a neighbour sideways never trims it below its smallest width.

## Verification
An automated sweep renders every tile at every width and height in its range, with normal
and worst-case data, and reports anything clipped, overlapping or too small to use.
