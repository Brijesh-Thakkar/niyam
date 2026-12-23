"""Keeps RBI's pages exactly as they arrived, in a private folder (COR-03, LAW-04).

Each body is one file, named by its SHA-256. ``index.jsonl`` gets one line each time that a page is
stored, even if its body was there already. Nothing is ever overwritten or deleted.
"""

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from niyam_corpus.fetch import Download
from niyam_corpus.page_text import looks_like_a_block
from niyam_corpus.pages import Page, direction_title

FETCHED = "fetched"
BY_HAND = "saved by hand"
_INDEX = "index.jsonl"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHARSET = re.compile(rb"<meta[^>]*charset\s*=\s*[\"']?\s*([a-z0-9_:.-]+)", re.IGNORECASE)


class NotStoredError(Exception):
    """This isn't the page that we want. The message is safe to show."""


class StoreError(Exception):
    """The store itself is damaged. Someone has to look at it."""


@dataclass(frozen=True)
class Entry:
    """One line of the index."""

    page: str
    address: str
    final_address: str | None
    """After any redirects. A page saved by hand has none."""
    how: str
    at: str
    """In UTC. For a page saved by hand, when it was stored."""
    status: int | None
    """A page saved by hand has none."""
    content_type: str
    charset: str
    size: int
    sha256: str


class Originals:
    """The store in one folder, which is created when it is first needed."""

    def __init__(self, folder: Path) -> None:
        """Nothing is read or written yet."""
        self._folder = folder
        self._index = folder / _INDEX

    def add_fetched(self, page: Page, download: Download) -> tuple[Entry, bool]:
        """Store an answer from RBI's site. Also say whether its body is new."""
        if download.status != 200:
            raise NotStoredError(f"status {download.status}")
        return self._add(
            page,
            download.body,
            Entry(
                page=page.name,
                address=page.address,
                final_address=download.address,
                how=FETCHED,
                at=download.fetched_at.astimezone(UTC).isoformat(),
                status=download.status,
                content_type=download.content_type,
                charset=download.charset,
                size=download.size,
                sha256=download.sha256,
            ),
        )

    def add_by_hand(self, page: Page, body: bytes, now: datetime) -> tuple[Entry, bool]:
        """Store an HTML page that the builder saved from a browser (COR-02)."""
        return self._add(
            page,
            body,
            Entry(
                page=page.name,
                address=page.address,
                final_address=None,
                how=BY_HAND,
                at=now.astimezone(UTC).isoformat(),
                status=None,
                content_type="text/html",
                charset=declared_charset(body),
                size=len(body),
                sha256=hashlib.sha256(body).hexdigest(),
            ),
        )

    def entries(self) -> list[Entry]:
        """Read the whole index, oldest first."""
        if not self._index.exists():
            return []
        *lines, rest = self._index.read_text(encoding="utf-8").split("\n")
        entries = [_entry(line, number) for number, line in enumerate(lines, 1)]
        if rest:  # a line that was cut off
            raise _damaged(len(lines) + 1)
        return entries

    def read(self, sha256: str) -> bytes:
        """Return a body, after checking that it is still the one that was stored."""
        if not _SHA256.fullmatch(sha256):
            raise StoreError("not a SHA-256")
        try:
            body = (self._folder / sha256).read_bytes()
        except FileNotFoundError:
            raise StoreError(f"{sha256} is missing") from None
        if hashlib.sha256(body).hexdigest() != sha256:
            raise StoreError(f"{sha256} has changed")
        return body

    def problems(self) -> list[str]:
        """Check every file against the index, and the other way round."""
        if not self._folder.exists():
            return []
        found = []
        expected = {entry.sha256 for entry in self.entries()}
        for sha256 in sorted(expected):
            try:
                self.read(sha256)
            except StoreError as error:
                found.append(str(error))
        others = {path.name for path in self._folder.iterdir()} - expected - {_INDEX}
        return found + [f"{name} isn't in the index" for name in sorted(others)]

    def _add(self, page: Page, body: bytes, entry: Entry) -> tuple[Entry, bool]:
        if entry.content_type not in page.accept:
            raise NotStoredError("unexpected content type")
        if hashlib.sha256(body).hexdigest() != entry.sha256:
            raise NotStoredError("the hash is wrong")
        if looks_like_a_block(body, entry.charset):
            raise NotStoredError("a block page")
        title = direction_title(body, entry.charset)
        if not page.has_title(title):
            raise NotStoredError("wrong title" if title else "no title of a Direction")

        self.entries()  # a damaged index must be repaired before anything is added
        is_new = not (self._folder / entry.sha256).exists()
        if is_new:
            self._write(body, entry.sha256)
        else:
            self.read(entry.sha256)
        self._append(entry)
        return entry, is_new

    def _write(self, body: bytes, sha256: str) -> None:
        """Write to a temporary file first, so that a file with a hash as its name is complete."""
        self._folder.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix="unfinished-", dir=self._folder)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(body)
                file.flush()
                os.fsync(file.fileno())
            temporary.chmod(0o400)
            temporary.rename(self._folder / sha256)
        finally:
            temporary.unlink(missing_ok=True)

    def _append(self, entry: Entry) -> None:
        with self._index.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())


def declared_charset(body: bytes) -> str:
    """Return the charset that a saved page gives for itself, or else UTF-8."""
    if body.startswith(b"\xef\xbb\xbf"):
        return "utf-8"
    found = _CHARSET.search(body[:4096])
    return found[1].decode("ascii").lower() if found else "utf-8"


def _entry(line: str, number: int) -> Entry:
    try:
        entry = Entry(**json.loads(line))
        is_right = _SHA256.fullmatch(entry.sha256)
    except (ValueError, TypeError):
        raise _damaged(number) from None
    if not is_right:
        raise _damaged(number)
    return entry


def _damaged(number: int) -> StoreError:
    return StoreError(f"line {number} of {_INDEX} is damaged")
