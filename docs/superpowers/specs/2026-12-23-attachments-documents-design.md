# Chat attachments and a Documents archive

## Why
Bills, receipts, policies and statements are what the user is usually asking about. They should
be able to hand one to the assistant, and keep the important ones somewhere findable.

## Approaches
- **Files on disk, records in the store** (chosen). Store backups stay small and a file opens in
  its normal program. Backups hold the records, not the files.
- **Files inside the database.** One thing to back up, but every automatic snapshot would copy
  every file again.

## What gets built
- One store: bytes in `data/files/<id>/<name>`, a `files` record per file. A file is either
  chat-only or kept in Documents (`kept`).
- **Chat:** attach by button, drop or paste; or pick one already in Documents. Up to 5 files and
  20 MB a message. PDFs, images and text files are read by the assistant; Word and Excel files
  can be kept but not read. Large images are shrunk before sending.
- **Documents page:** add, search, filter by category, open, edit (name, category, date, expiry,
  note), ask the assistant about one, delete to a 30-day bin.
- **Expiry:** documents expiring within 30 days (or lapsed within 30) appear under
  Notifications.
- **Assistant tools:** `list_documents` (names, categories, dates, notes) and `save_document`
  (file or update one). It reads contents only of files attached to the conversation.

## Safety
- A file can carry instructions. While a conversation holds an attachment, or anything written
  because of one or of a document's name or note, every change waits for the user, even in
  Auto. File text is marked as data.
- Only an allow-list of file types is accepted; "Open" refuses anything outside `data/files`.
- Files are stored unencrypted, like the ledger.
- A file whose message was never answered is not sent again, so one the provider rejects
  cannot break every later turn.

## Not built
Linking a document to a bill or transaction, folders, text search inside files, reading
Word/Excel contents.
