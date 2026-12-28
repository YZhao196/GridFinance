"""Files the user attaches or keeps.

The bytes live in ``data/files/<id>/<name>``; the record lives in the store. A record is either
chat-only (``kept`` false, removed once nothing refers to it) or a document in the archive.
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from finance_tool.store.entities import StoredFile
from finance_tool.store.store import Store, new_id

CATEGORIES = ("Tax", "Insurance", "Receipts", "Statements", "Contracts", "Identity",
              "Warranty", "Other")
# The allow-list: "Open" hands these to the OS, so nothing that runs by itself. (OpenDocument
# files can hold macros, which office apps ask about before running.)
KINDS = {
    ".pdf": "application/pdf",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".heic": "image/heic",
    ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv", ".ofx": "text/plain",
    ".qif": "text/plain",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
}
TEXT_KINDS = {".txt", ".md", ".csv", ".ofx", ".qif"}
MODEL_IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_BYTES = 20 * 1024 * 1024
BIN_DAYS = 30
EXPIRY_DAYS = 30
_DEVICE = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)\s*(\.|$)")


class DocumentError(ValueError):
    """A file that cannot be accepted; the message is for the user."""


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def folder(store: Store) -> Path:
    if store.data_dir is None:
        raise DocumentError("this store has no folder for files")
    return Path(store.data_dir) / "files"


def path_of(store: Store, record: StoredFile | None) -> Path | None:
    """The file on disk; None when it is missing or the record points somewhere it must not."""
    if record is None or store.data_dir is None:
        return None
    try:
        root = folder(store).resolve()
        target = (root / record.path).resolve()
        ok = root in target.parents and target.suffix.lower() in KINDS and target.is_file()
    except (OSError, ValueError):
        return None
    return target if ok else None


def check(name: str, data: bytes) -> None:
    if _suffix(name) not in KINDS:
        raise DocumentError(f"{name}: that file type is not supported")
    if not data:
        raise DocumentError(f"{name} is empty")
    if len(data) > MAX_BYTES:
        raise DocumentError(f"{name} is larger than 20 MB")


def add(store: Store, name: str, data: bytes, *, kept: bool, now: datetime) -> StoredFile:
    """Save ``data`` under ``name`` (already a safe basename). The same bytes are stored once."""
    check(name, data)
    digest = hashlib.sha256(data).hexdigest()
    for record in store.doc.files:
        same = record.sha256 == digest and record.deleted_at is None
        path = path_of(store, record) if same else None
        # The file on disk may have been edited since it was stored, so compare the bytes.
        if path is not None and _holds(path, data):
            if kept and not record.kept:
                record.kept, record.name = True, name
                store.update("files", record)
            return record
    ident, ext = new_id("files"), _suffix(name)
    # Short on disk: a Windows path has little room left under a long data folder.
    stem = name[:-len(ext)][:60].strip().rstrip(". ") or "file"
    if _DEVICE.match(stem):                     # "NUL .txt" strips to the device name
        stem = f"upload-{stem}"
    target = folder(store) / ident / f"{stem}{ext}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return store.add("files", StoredFile(
        id=ident, name=name, path=f"{ident}/{target.name}", mime=KINDS[ext], size=len(data),
        sha256=digest, kept=kept, added_at=now))


def _holds(path: Path, data: bytes) -> bool:
    try:
        return path.read_bytes() == data
    except OSError:                 # locked by another program: store the upload afresh
        return False


def _discard(path: Path) -> bool:
    """Delete one stored file and its folder; False when something is holding it."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    try:
        path.parent.rmdir()
    except OSError:
        pass
    return True


@contextmanager
def adding(store: Store):
    """Whatever ``add`` writes inside is deleted again if the block fails, a refused save
    included."""
    known = {r.id for r in store.doc.files}
    try:
        yield
    except BaseException:
        for record in [r for r in store.doc.files if r.id not in known]:
            path = path_of(store, record)
            store.remove("files", record.id)
            if path is not None:
                _discard(path)
        raise


def remove(store: Store, records: list[StoredFile], save) -> list[StoredFile]:
    """Take the records out, ``save``, and only then delete their bytes, so a refused save
    loses nothing. Returns those whose bytes are held open; their records stay."""
    before = list(store.doc.files)
    doomed = [(r, path_of(store, r)) for r in records]
    for record in records:
        store.remove("files", record.id)
    try:
        save()
    except BaseException:
        store.doc.files = before
        raise
    stuck = [r for r, path in doomed if path is not None and not _discard(path)]
    if stuck:
        store.doc.files.extend(stuck)
        store.save()
    return stuck


def referred(store: Store) -> set[str]:
    """The files a chat message or a waiting change still points at."""
    used = {i for m in store.doc.messages for i in (m.files or [])}
    return used | {str((p.args or {}).get("file_id") or "") for p in store.doc.proposals}


def purge(store: Store, now: datetime, save=None) -> int:
    """Drop chat files nothing refers to any more, and documents binned over 30 days ago."""
    used = referred(store)
    stale = now - timedelta(days=BIN_DAYS)
    doomed = [r for r in store.doc.files
              if (not r.kept and r.id not in used)
              or (r.deleted_at is not None and r.deleted_at < stale)]
    if not doomed and save is None:
        return 0
    return len(doomed) - len(remove(store, doomed, save or store.save))


def expiring(files: list[StoredFile], today: date) -> list[tuple[int, StoredFile]]:
    """Kept documents that expire soon or lapsed recently, as (days left, record); what is
    still to come is first, soonest first."""
    found = [((r.expires - today).days, r) for r in files
             if r.kept and r.deleted_at is None and r.expires is not None]
    return sorted((pair for pair in found if -EXPIRY_DAYS <= pair[0] <= EXPIRY_DAYS),
                  key=lambda pair: (pair[0] < 0, abs(pair[0]), pair[1].name))
