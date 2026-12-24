"""The commands for the private store: `make fetch`, `make ingest` and `make originals`.

They print names, titles and numbers, never the text of a page (LAW-04). Only the builder runs
`make fetch`, because it opens RBI's site.
"""

import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from niyam_core.clock import Clock, SystemClock
from niyam_corpus.fetch import MAX_BYTES, Fetcher, FetchError, Reason, RunStoppedError
from niyam_corpus.originals import Entry, NotStoredError, Originals, StoreError, declared_charset
from niyam_corpus.pages import PAGES, direction_title

FOLDER = Path(__file__).resolve().parents[4] / "data" / "originals"
_RESULT_COLUMNS = ("Page", "Result", "Title", "Bytes")


def fetch(names: str, store: Originals, fetcher: Fetcher) -> int:
    """Fetch the named pages, or "all". The first refusal ends the run."""
    wanted = list(PAGES) if names.strip() == "all" else list(dict.fromkeys(names.split()))
    if not wanted or not set(wanted) <= set(PAGES):
        return _usage('make fetch PAGES="name name", or PAGES=all')
    try:
        store.entries()
    except StoreError as error:
        return _problem(error)

    stopped: RunStoppedError | None = None
    all_stored = True
    _header(*_RESULT_COLUMNS)
    for name in wanted:
        page, title, size = PAGES[name], "", 0
        if stopped:
            result = "not tried"
        else:
            try:
                download = fetcher.get(page.address, page.accept)
                title = direction_title(download.body, download.charset)
                size = download.size
                result = _stored(store.add_fetched(page, download))
            except RunStoppedError as error:
                stopped, result = error, f"REFUSED: {error}"
            except (FetchError, NotStoredError, StoreError) as error:
                result = f"FAILED: {error}"
        all_stored &= result in {"stored", "already stored"}
        _row(name, result, title or "-", f"{size:,}" if size else "-")

    if stopped:
        print("\nThe site refused, so nothing more was asked. Don't try to get around it.")
        print("You can save the pages from a browser, and use make ingest.")
        if stopped.retry_at:
            print(f"It said to come back after {stopped.retry_at.astimezone(UTC):%F %H:%M} UTC.")
    return 0 if all_stored else 1


def ingest(name: str, file: str, store: Originals, clock: Clock) -> int:
    """Store a page that the builder saved from a browser (COR-02)."""
    if name not in PAGES or not file:
        return _usage("make ingest PAGE=name FILE=path")
    path, title, size = Path(file), "", 0
    try:
        if path.suffix.lower() not in {".html", ".htm"}:
            raise NotStoredError("not an .html file")
        with path.open("rb") as opened:
            body = opened.read(MAX_BYTES + 1)
        size = len(body)
        if size > MAX_BYTES:
            raise NotStoredError(Reason.TOO_LARGE.value)
        title = direction_title(body, declared_charset(body))
        result = _stored(store.add_by_hand(PAGES[name], body, clock.now()))
    except OSError:
        result = "FAILED: the file can't be read, or the store can't be written"
    except (NotStoredError, StoreError) as error:
        result = f"FAILED: {error}"
    _header(*_RESULT_COLUMNS)
    _row(name, result, title or "-", f"{size:,}" if size else "-")
    return 1 if result.startswith("FAILED") else 0


def show(store: Originals) -> int:
    """List the store, and check every hash."""
    try:
        entries, problems = store.entries(), store.problems()
    except StoreError as error:
        return _problem(error)
    _header("Page", "How", "UTC", "Bytes", "SHA-256")
    for entry in entries:
        at = datetime.fromisoformat(entry.at)
        _row(entry.page, entry.how, f"{at:%F %H:%M}", f"{entry.size:,}", entry.sha256[:12])
    files = len({entry.sha256 for entry in entries})
    print(f"\n{len(entries)} entries, {files} files.", end=" ")
    print("Something is wrong." if problems else "Every hash is right.")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    return 1 if problems else 0


def main(arguments: Sequence[str], environment: Mapping[str, str]) -> int:
    """Run one command. make passes PAGES, PAGE and FILE as environment variables."""
    store = Originals(FOLDER)
    match arguments:
        case ["fetch"]:
            return fetch(environment.get("PAGES", ""), store, Fetcher())
        case ["ingest"]:
            page, file = environment.get("PAGE", ""), environment.get("FILE", "")
            return ingest(page, file, store, SystemClock())
        case ["originals"]:
            return show(store)
        case _:
            return _usage("make fetch, make ingest or make originals")


def _stored(added: tuple[Entry, bool]) -> str:
    return "stored" if added[1] else "already stored"


def _usage(command: str) -> int:
    print(f"Use {command}\nThe names are:")
    for name in PAGES:
        print(f"  {name}")
    return 2


def _problem(error: StoreError) -> int:
    print(f"PROBLEM: {error}")
    return 1


def _header(*names: str) -> None:
    _row(*names)
    _row(*["---"] * len(names))


def _row(*cells: str) -> None:
    print(f"| {' | '.join(cells)} |", flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
