# Assistant redesign

Request: "redesign the AI chat with user tools and information (realistic ones user would
need) and ai agent capabilities."

## One assistant, two sizes

The dashboard tile and the side drawer render the same component and share one
conversation state, so they never disagree and closing the drawer does not lose a run in
progress. Four views: **Chat**, **Tasks**, **Changes**, **Tools**.

## Information

- **At a glance:** net worth, spent this month against the same days last month, due in
  the next 7 days, overdue, uncategorised. Each figure starts a question about itself.
  Shown beside the chat when there is room, otherwise on the empty chat and under Tasks.
- **What it can see** (Tools): how much ledger there is, whether the profile is included,
  and whether that leaves this computer.

## User tools

- A task list grouped Understand / Tidy up / Plan ahead. Tasks that need a detail fill the
  composer instead of sending.
- Save a reply to the Notepad.
- Changes: what the assistant has changed, each with Undo (24 hours).
- Change mode (Read-only / Ask first / Auto) from the composer.

## Agent capabilities

- Steps appear in plain words while the agent works.
- Proposed changes say what will change, and can be applied or dismissed all at once.
- Stop ends the run on the server, not just on screen.
- Auto mode records an undo for each change, as Ask first already does.
- Two new tools: `save_goal` and `update_bill`. Budgets come from categorised plan
  expenses, so `add_expense` already covers them.
- A new price applies from the next unpaid due date. Earlier and paid ones keep the old
  amount, and the bill keeps its id so goals stay linked.

Writes keep the existing gates: Read-only refuses, Ask first queues, and anything that
could have been prompted by imported text waits for approval in every mode.

## Not doing

Token streaming, several conversations, file attachments, voice. The agent still cannot
move money or delete ledger rows.
