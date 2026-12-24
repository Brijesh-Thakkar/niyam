"""Keeps the releases in Postgres, and moves them from step to step (COR-30, COR-31, COR-33).

Every step is one transaction, and only one can run at a time. Publishing and rollback move one
pointer. Nothing that a release holds is changed or deleted, so older ones stay complete.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Connection, Engine, RowMapping, text

from niyam_core.canonical import sha256_of
from niyam_core.clock import Clock, today_ist
from niyam_corpus.dates import Dates
from niyam_corpus.pieces import store_index, stored_manifest
from niyam_corpus.release import (
    Content,
    ReleaseError,
    State,
    basis_from_json,
    basis_to_json,
    check_step,
    content_sha256,
)
from niyam_corpus.versions import Version

ONLINE = 3
"""The live release and the two before it (COR-33). A rollback goes no further back."""
_LOCK = 7_305_113  # any fixed number: one step at a time

_VERSIONS = """
SELECT v.*, p.parent_id, o.title, o.reference FROM release_items i
JOIN paragraph_versions v USING (paragraph_id, version)
JOIN paragraphs p USING (paragraph_id)
JOIN instruments o ON (o.instrument_id, o.original_sha256) = (v.instrument_id, v.original_sha256)
WHERE i.release_id = :release
"""


@dataclass(frozen=True)
class Release:
    """One row, without its content."""

    name: str
    state: State
    created_at: datetime
    approved_at: datetime | None
    first_live_at: datetime | None
    manifest_sha256: str | None
    review: dict[str, Any] | None


@dataclass(frozen=True)
class Found:
    """A version in a release, with the Direction that it is from."""

    version: Version
    number: int
    title: str
    reference: str


class Releases:
    """The releases in one database. It needs the owner's role: the API can only read."""

    def __init__(self, engine: Engine, clock: Clock) -> None:
        """Nothing is read or written yet."""
        self._engine = engine
        self._clock = clock

    def build(self, assemble: Callable[[], Content]) -> str:
        """Make a candidate. If anything fails, the release is rejected and has no content."""
        with self._step() as connection:
            name = self._next_name(connection)
            connection.execute(
                text(
                    "INSERT INTO releases (release_id, state, created_at)"
                    " VALUES (:name, 'building', :now)"
                ),
                {"name": name, "now": self._clock.now()},
            )
        is_built = False
        try:
            content = assemble()
            with self._step() as connection:
                _store(connection, name, content)
                _move(connection, name, State.CANDIDATE)
            is_built = True
        finally:
            if not is_built:
                with self._step() as connection:
                    _move(connection, name, State.REJECTED)
        return name

    def approve(self, name: str, typed: str) -> None:
        """Let a person approve a candidate, by typing its name (non-negotiable 5)."""
        if typed != name:
            raise ReleaseError(f"that isn't {name}, so nothing was approved")
        with self._step() as connection:
            _verify(connection, name)
            _move(connection, name, State.APPROVED, "approved_at = :now", now=self._clock.now())

    def publish(self, name: str) -> None:
        """Make an approved release the live one."""
        with self._step() as connection:
            release, live = _get(connection, name), _live(connection)
            if release.state is not State.APPROVED:
                raise ReleaseError(f"{name} is {release.state.value}, not approved")
            if live and live > name:
                raise ReleaseError(f"{live} is live, and it is newer than {name}")
            self._make_live(connection, name, live)

    def rollback(self, to: str = "") -> str:
        """Go back to the release before the live one, or to another that is still online."""
        with self._step() as connection:
            live = _live(connection)
            if not live:
                raise ReleaseError("no release is live")
            online = [release.name for release in _online(connection)]
            older = [name for name in online if name < live]
            name = to or next(iter(older), "")
            if not name:
                raise ReleaseError(f"there is no release before {live}")
            if name not in online or name == live:
                others = [one for one in online if one != live]
                raise ReleaseError(f"{name} isn't one of: {', '.join(others) or 'none'}")
            self._make_live(connection, name, live)
            return name

    def all(self) -> list[Release]:
        """List every release, newest first."""
        with self._engine.connect() as connection:
            rows = connection.execute(text("SELECT * FROM releases ORDER BY release_id DESC"))
            return [_release(row) for row in rows.mappings()]

    def get(self, name: str) -> Release:
        """Return one release."""
        with self._engine.connect() as connection:
            return _get(connection, name)

    def live(self) -> str | None:
        """Return the name that the pointer holds."""
        with self._engine.connect() as connection:
            return _live(connection)

    def online(self) -> list[str]:
        """Return the live release and those that a rollback can go to, newest first."""
        with self._engine.connect() as connection:
            return [release.name for release in _online(connection)]

    def find(self, name: str, paragraph_id: str | None = None) -> list[Found]:
        """Return the versions that a release holds to be true, of one paragraph or of all."""
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"{_VERSIONS} AND v.known_to IS NULL"
                    " AND (CAST(:paragraph AS text) IS NULL OR paragraph_id = :paragraph)"
                    " ORDER BY v.valid_from NULLS LAST, paragraph_id, version"
                ),
                {"release": name, "paragraph": paragraph_id},
            )
            return [
                Found(_version(row), row["version"], row["title"], row["reference"])
                for row in rows.mappings()
            ]

    @contextmanager
    def _step(self) -> Iterator[Connection]:
        with self._engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": _LOCK})
            yield connection

    def _next_name(self, connection: Connection) -> str:
        """Return the next number of this year, such as 2027.03."""
        year = f"{today_ist(self._clock):%Y}"
        last = connection.scalar(
            text("SELECT max(release_id) FROM releases WHERE starts_with(release_id, :year)"),
            {"year": f"{year}."},
        )
        return f"{year}.{int(last[-2:]) + 1 if last else 1:02}"

    def _make_live(self, connection: Connection, name: str, live: str | None) -> None:
        """Retire the live release and move the pointer, in the transaction of the caller."""
        _verify(connection, name)
        if live:
            _move(connection, live, State.RETIRED)
        _move(
            connection,
            name,
            State.LIVE,
            "first_live_at = coalesce(first_live_at, :now)",
            now=self._clock.now(),
        )
        connection.execute(
            text(
                "INSERT INTO live_release (release_id) VALUES (:name)"
                " ON CONFLICT (only_row) DO UPDATE SET release_id = excluded.release_id"
            ),
            {"name": name},
        )


def _get(connection: Connection, name: str) -> Release:
    rows = connection.execute(
        text("SELECT * FROM releases WHERE release_id = :name"), {"name": name}
    )
    row = rows.mappings().one_or_none()
    if row is None:
        raise ReleaseError(f"there is no release {name}")
    return _release(row)


def _release(row: RowMapping) -> Release:
    return Release(
        row["release_id"],
        State(row["state"]),
        row["created_at"],
        row["approved_at"],
        row["first_live_at"],
        row["manifest_sha256"],
        row["review"],
    )


def _live(connection: Connection) -> str | None:
    found: str | None = connection.scalar(text("SELECT release_id FROM live_release"))
    return found


def _online(connection: Connection) -> list[Release]:
    rows = connection.execute(
        text(
            "SELECT * FROM releases WHERE state IN ('live', 'retired')"
            " ORDER BY release_id DESC LIMIT :online"
        ),
        {"online": ONLINE},
    )
    return [_release(row) for row in rows.mappings()]


def _move(connection: Connection, name: str, then: State, also: str = "", **values: object) -> None:
    check_step(name, _get(connection, name).state, then)
    connection.execute(
        text(
            f"UPDATE releases SET {', '.join(filter(None, ['state = :state', also]))}"  # noqa: S608
            " WHERE release_id = :name"
        ),
        {"state": then.value, "name": name, **values},
    )


def _store(connection: Connection, name: str, content: Content) -> None:
    connection.execute(
        text(
            "INSERT INTO instruments VALUES (:name, :sha, :entity, :topic, :title, :reference,"
            " :address, :issued_on, :updated_as_on, :fetched_at) ON CONFLICT DO NOTHING"
        ),
        [
            {
                "name": page.name,
                "sha": snapshot.sha256,
                "entity": page.entity,
                "topic": page.topic,
                "title": title,
                "reference": snapshot.dated.reference,
                "address": page.address,
                "issued_on": snapshot.dated.issued_on,
                "updated_as_on": snapshot.dated.updated_as_on,
                "fetched_at": snapshot.known_from,
            }
            for page, snapshot, title in content.snapshots
        ],
    )
    notes = [
        {
            "name": page.name,
            "sha": snapshot.sha256,
            "position": position,
            "number": note.number,
            "text": note.text.exact,
            "change": note.change,
            "date": note.effective,
            "title": note.amendment[0] if note.amendment else None,
            "address": note.amendment[1] if note.amendment else None,
            "places": json.dumps(note.nodes),
        }
        for page, snapshot, _ in content.snapshots
        for position, note in enumerate(snapshot.direction.footnotes, 1)
    ]
    if notes:
        connection.execute(
            text(
                "INSERT INTO footnotes VALUES (:name, :sha, :position, :number, :text, :change,"
                " :date, :title, :address, CAST(:places AS jsonb)) ON CONFLICT DO NOTHING"
            ),
            notes,
        )
    known = {
        (row.paragraph_id, row.content_sha256): row.version
        for row in connection.execute(
            text("SELECT paragraph_id, content_sha256, version FROM paragraph_versions")
        )
    }
    last: dict[str, int] = {}
    for (paragraph_id, _), number in known.items():
        last[paragraph_id] = max(number, last.get(paragraph_id, 0))
    new, items = [], []
    for version in content.versions:
        key = version.paragraph_id, content_sha256(version)
        if key not in known:
            known[key] = last[key[0]] = last.get(key[0], 0) + 1
            new.append(_row(version, known[key], key[1]))
        items.append({"release": name, "paragraph": key[0], "version": known[key]})
    if new:
        connection.execute(
            text(
                "INSERT INTO paragraphs VALUES (:paragraph, :instrument, :parent)"
                " ON CONFLICT DO NOTHING"
            ),
            new,
        )
        connection.execute(
            text(
                "INSERT INTO paragraph_versions VALUES (:paragraph, :version, :instrument, :sha,"
                " :kind, CAST(:headings AS jsonb), :exact, :search, :valid_from,"
                " CAST(:from_basis AS jsonb), :valid_to, CAST(:to_basis AS jsonb), :known_from,"
                " :known_to, :content)"
            ),
            new,
        )
    connection.execute(
        text("INSERT INTO release_items VALUES (:release, :paragraph, :version)"), items
    )
    if content.index:
        store_index(connection, name, content.index, known)
    connection.execute(
        text(
            "UPDATE releases SET manifest = CAST(:manifest AS jsonb), manifest_sha256 = :sha,"
            " review = CAST(:review AS jsonb) WHERE release_id = :name"
        ),
        {
            "manifest": json.dumps(content.manifest),
            "sha": sha256_of(content.manifest),
            "review": json.dumps(content.review, ensure_ascii=False),
            "name": name,
        },
    )


def _row(version: Version, number: int, content: str) -> dict[str, object]:
    dates = version.dates
    return {
        "paragraph": version.paragraph_id,
        "parent": version.parent_id,
        "version": number,
        "instrument": version.paragraph_id.partition("/")[0],
        "sha": version.original_sha256,
        "kind": version.kind,
        "headings": json.dumps(version.headings, ensure_ascii=False),
        "exact": version.text,
        "search": version.search,
        "valid_from": dates.valid_from,
        "from_basis": _basis_text(basis_to_json(dates.from_basis)),
        "valid_to": dates.valid_to,
        "to_basis": _basis_text(basis_to_json(dates.to_basis)),
        "known_from": version.known_from.astimezone(UTC),
        "known_to": version.known_to.astimezone(UTC) if version.known_to else None,
        "content": content,
    }


def _basis_text(basis: dict[str, Any] | None) -> str | None:
    return json.dumps(basis, ensure_ascii=False) if basis else None


def _version(row: RowMapping) -> Version:
    valid_from: date | None = row["valid_from"]
    valid_to: date | None = row["valid_to"]
    return Version(
        paragraph_id=row["paragraph_id"],
        parent_id=row["parent_id"],
        kind=row["kind"],
        headings=tuple(row["headings"]),
        text=row["text_exact"],
        original_sha256=row["original_sha256"],
        dates=Dates(
            valid_from,
            basis_from_json(row["from_basis"]),
            valid_to,
            basis_from_json(row["to_basis"]),
        ),
        known_from=row["known_from"],
        known_to=row["known_to"],
    )


def _verify(connection: Connection, name: str) -> None:
    """Check that the stored rows are still what the manifest says."""
    row = connection.execute(
        text("SELECT manifest, manifest_sha256 FROM releases WHERE release_id = :name"),
        {"name": name},
    ).one_or_none()
    if row is None:
        raise ReleaseError(f"there is no release {name}")
    if row.manifest is None or sha256_of(row.manifest) != row.manifest_sha256:
        raise ReleaseError(f"{name} doesn't match its manifest")
    stored: dict[str, set[str]] = {}
    for one in connection.execute(text(_VERSIONS), {"release": name}).mappings():
        version = _version(one)
        stored.setdefault(version.paragraph_id, set()).add(content_sha256(version))
    if stored != {key: set(hashes) for key, hashes in row.manifest["paragraphs"].items()}:
        raise ReleaseError(f"{name} doesn't match its manifest")
    if stored_manifest(connection, name) != row.manifest.get("search"):
        raise ReleaseError(f"the search data of {name} doesn't match its manifest")
