"""The commands for releases: `make release-build` and the others, `make show`, `make check-dates`.

They use a Postgres on this computer, whose files are in data/postgres, and never the production
database. They print rule text, so their output must not go into a tracked file (LAW-04).
"""

import os
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from local_postgres import kept_database, kept_postgres, local_postgres, new_database
from niyam_api.migrate import upgrade
from niyam_core.clock import IST, Clock, FixedClock, SystemClock, ist_day_start_utc, today_ist
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.dates import Status, status, status_now
from niyam_corpus.originals import Originals
from niyam_corpus.pages import RELEASED, SWITCH
from niyam_corpus.release import Content, ReleaseError, State, assemble, dates_to_json
from niyam_corpus.releases import Found, Releases
from niyam_retrieval.index import prepare
from niyam_retrieval.vectors import VectorStore
from processes import stop_cleanly_on_signals

DATA = Path(__file__).resolve().parents[3] / "data"
SWITCH_DAY = date(2027, 4, 1)
MEANING = {
    Status.IN_FORCE: "current on this date",
    Status.FUTURE: "published, starts later",
    Status.FUTURE_UNDATED: "published, start date not announced",
    Status.SUPERSEDED: "replaced by a newer text",
    Status.REPEALED: "withdrawn",
    Status.UNKNOWN: "not confirmed, so Niyam doesn't answer from it",
}


class Commands:
    """Each command returns the exit code."""

    def __init__(
        self, releases: Releases, store: Originals, vectors: VectorStore, clock: Clock
    ) -> None:
        """Use the releases of one database, and the originals and vectors of one folder."""
        self._vectors = vectors
        self._releases = releases
        self._store = store
        self._clock = clock

    def build(self) -> int:
        """Make a candidate from the 8 Directions."""
        name = self._releases.build(lambda: self._content())
        parts = len(self._releases.find(name))
        print(f"{name} is a candidate, with {parts:,} parts of {len(RELEASED)} Directions.")
        print("Nothing is public. Next: make release-review")
        return 0

    def _content(self) -> Content:
        return prepare(assemble(self._store, RELEASED)).with_vectors(EMBEDDING_MODEL, self._vectors)

    def review(self, name: str) -> int:
        """Show the dates with their basis, and everything that a person has to look at."""
        name = name or self._newest(State.CANDIDATE)
        release = self._releases.get(name)
        if release.review is None:
            raise ReleaseError(f"{name} has no content, because its build failed")
        print(f"Release {name}: {release.state.value}, manifest {release.manifest_sha256}")
        for one in release.review["directions"]:
            _print_direction(one)
        if search := release.review.get("search"):
            _print_search(search)
        problems = release.review["problems"]
        for origin, title in (("dates", "DATES TO REVIEW"), ("parser", "ERRORS OF THE PARSER")):
            found = [problem for problem in problems if problem["from"] == origin]
            print(f"\n{title}: {len(found)}")
            for problem in found:
                print(f"  {problem['page']}: {problem['what']}: {problem['where']}")
        return 0

    def approve(self, name: str, ask: Callable[[str], str]) -> int:
        """Show the review, then ask for the name. Only the builder may answer."""
        name = name or self._newest(State.CANDIDATE)
        self.review(name)
        print("\nApproving says that you checked these dates against RBI's pages.")
        typed = ask(f"Type {name} to approve it, or anything else to stop: ").strip()
        self._releases.approve(name, typed)
        print(f"{name} is approved. It isn't live yet. Next: make release-publish")
        return 0

    def publish(self, name: str) -> int:
        """Make an approved release live."""
        name = name or self._newest(State.APPROVED)
        self._releases.publish(name)
        print(f"{name} is live in the database on this computer.")
        return 0

    def rollback(self, name: str) -> int:
        """Go back to an earlier release."""
        print(f"{self._releases.rollback(name)} is live in the database on this computer.")
        return 0

    def status(self) -> int:
        """List the releases."""
        live, online = self._releases.live(), self._releases.online()
        for release in self._releases.all():
            can_return = " (a rollback can use it)" if release.name in online else ""
            made = f"{release.created_at.astimezone(IST):%F %H:%M} IST"
            print(f"{release.name}  {release.state.value:<9}  built {made}", end="")
            print(" <- live" if release.name == live else can_return)
        if not live:
            print("No release is live.")
        return 0

    def show(self, paragraph_id: str, day: str) -> int:
        """Print one paragraph on one day."""
        try:
            chosen = date.fromisoformat(day) if day else today_ist(self._clock)
        except ValueError:
            paragraph_id = ""
        if not paragraph_id:
            print('Use make show ID="cb-kyc-2025/42(1)" DATE=2026-12-24')
            return 2
        name = self._releases.live()
        if not name:
            waiting = (State.APPROVED, State.CANDIDATE)
            name = next((r.name for r in self._releases.all() if r.state in waiting), None)
            if not name:
                raise ReleaseError("there is no release yet. Use make release-build")
            print(f"NOT LIVE: {name} is {self._releases.get(name).state.value}. Only you see this.")
        found = self._releases.find(name, paragraph_id)
        if not found:
            print(f"There is no {paragraph_id} in {name}.")
            if above := self._above(name, paragraph_id):
                print(f"The nearest part above it is {above}.")
            return 1
        for one in found:
            _print_version(one, chosen, name)
        return 0

    def _above(self, name: str, paragraph_id: str) -> str:
        while paragraph_id.endswith(")"):
            paragraph_id = paragraph_id.rpartition("(")[0]
            if self._releases.find(name, paragraph_id):
                return paragraph_id
        return ""

    def _newest(self, state: State) -> str:
        for release in self._releases.all():
            if release.state is state:
                return release.name
        raise ReleaseError(f"no release is {state.value}")


def check_dates(releases: Releases, store: Originals) -> int:
    """Load the two pages on asset classification, and let a fake clock pass midnight."""
    name = releases.build(lambda: assemble(store, SWITCH))
    midnight = ist_day_start_utc(SWITCH_DAY)
    moments = [
        ("31 March 2027, 12:00", midnight - timedelta(hours=12)),
        ("31 March 2027, 23:59:59", midnight - timedelta(seconds=1)),
        ("1 April 2027, 00:00", midnight),
        ("1 April 2027, 12:00", midnight + timedelta(hours=12)),
    ]
    found = releases.find(name)
    print("One program, one database, no restart. Only the clock changes.\n")
    print("| India time | UTC | Direction | Status of its parts |\n| --- | --- | --- | --- |")
    is_right = True
    for label, moment in moments:
        clock = FixedClock(moment)
        for page in SWITCH:
            parts = [one for one in found if one.version.paragraph_id.startswith(f"{page}/")]
            seen = Counter(status_now(one.version.dates, clock).value for one in parts)
            text = ", ".join(f"{count} {value}" for value, count in seen.items())
            print(f"| {label} | {moment:%d %B %H:%M:%S} | {page} | {text} |")
            is_old, is_before = page == SWITCH[0], moment < midnight
            expected = Status.IN_FORCE if is_old == is_before else None
            expected = expected or (Status.FUTURE if is_before else Status.REPEALED)
            is_right &= bool(parts) and set(seen) == {expected.value}
    print("\nThe switch is right." if is_right else "\nPROBLEM: the switch is wrong.")
    return 0 if is_right else 1


def _print_direction(one: Mapping[str, Any]) -> None:
    print(f"\n{one['page']}: {one['title']}")
    print(f"  {one['parts']} parts, {one['words_kept_percent']:.3f}% of the words kept")
    print(f"  Issued on {one['issued_on'] or 'an unknown date'}", end="")
    updated = one["updated_as_on"]
    print(f'. "Updated as on" {updated}, for information only' if updated else "")
    _print_dates(one["start"], "  ")
    for other in one["other_dates"]:
        parts = other["parts"]
        print(f"  Other dates for {len(parts)} of its parts: {', '.join(parts)}")
        _print_dates(other["dates"], "    ")


def _print_search(search: Mapping[str, Any]) -> None:
    print(f"\nSEARCH: {search['pieces']:,} pieces, embedded with {search['model']}")
    print(
        "  Words outside the numbered parts, such as prefaces and forms, which search never finds:"
    )
    for page, words in search["words_outside"].items():
        print(f"    {page}: {words:,}")
    unresolved = search["unresolved"]
    print(f"  References that we can't follow, so they are only recorded: {len(unresolved)}")
    for one in unresolved:
        print(f"    {one['where']}: {one['printed']}")


def _print_dates(dates: Mapping[str, Any], indent: str) -> None:
    for word, day, basis in (
        ("Starts", dates["valid_from"], dates["from_basis"]),
        ("Ends before", dates["valid_to"], dates["to_basis"]),
    ):
        if day or basis or word == "Starts":
            print(f"{indent}{word}: {day or 'unknown'}", end="")
            print(f" [{basis['kind']}]" if basis else "")
        for source in basis["sources"] if basis else ():
            print(f'{indent}  {source["document"]}, {source["place"]}: "{source["words"]}"')


def _print_version(one: Found, day: date, release: str) -> None:
    version = one.version
    found = status(version.dates, day)
    print(f"\n{version.paragraph_id}@v{one.number}, in release {release}")
    print(f"{one.title}\n{' / '.join(one.reference.splitlines())}")
    for heading in version.headings:
        print(f"  {heading}")
    if version.parent_id:
        print(f"  Inside {version.parent_id}")
    print(f"\n{version.text}\n")
    print(f"On {day}: {found.value} ({MEANING[found]})")
    _print_dates(dates_to_json(version.dates), "")
    print(f"Known to Niyam since {version.known_from.astimezone(UTC):%F %H:%M} UTC")
    print("Source: Reserve Bank of India. A student project, not affiliated with RBI, and not")
    print("legal advice. Check the official document.")


@contextmanager
def _releases(server_folder: Path | None, clock: Clock) -> Iterator[Releases]:
    """Open the kept database, or a temporary one if there is no folder."""
    if server_folder is None:
        with (
            local_postgres() as server,
            new_database(server) as urls,
            _opened(urls.owner, clock) as releases,
        ):
            yield releases
    else:
        with (
            kept_postgres(server_folder) as server,
            _opened(kept_database(server).owner, clock) as releases,
        ):
            yield releases


@contextmanager
def _opened(owner: URL, clock: Clock) -> Iterator[Releases]:
    upgrade(owner)
    engine = create_engine(owner, poolclass=NullPool)
    try:
        yield Releases(engine, clock)
    finally:
        engine.dispose()


def _ask(question: str) -> str:
    """Ask in a real terminal, so that no script can approve a release."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ReleaseError("only a person can approve. Run this yourself, in a real terminal")
    return input(question)


def main(
    arguments: Sequence[str],
    environment: Mapping[str, str],
    data: Path = DATA,
    clock: Clock | None = None,
    ask: Callable[[str], str] = _ask,
) -> int:
    """Run one command. make passes RELEASE, ID and DATE as environment variables."""
    clock = clock or SystemClock()
    store = Originals(data / "originals")
    command = arguments[0] if len(arguments) == 1 else ""
    name = environment.get("RELEASE", "")
    try:
        if command == "check-dates":
            with _releases(None, clock) as releases:
                return check_dates(releases, store)
        with _releases(data / "postgres", clock) as releases:
            commands = Commands(releases, store, VectorStore(data / "vectors"), clock)
            match command:
                case "build":
                    return commands.build()
                case "review":
                    return commands.review(name)
                case "approve":
                    return commands.approve(name, ask)
                case "publish":
                    return commands.publish(name)
                case "rollback":
                    return commands.rollback(name)
                case "status":
                    return commands.status()
                case "show":
                    return commands.show(environment.get("ID", ""), environment.get("DATE", ""))
                case _:
                    print("Use one of the make commands: release-build, release-review and so on")
                    return 2
    except (ReleaseError, RuntimeError) as error:
        print(f"PROBLEM: {error}")
        return 1


if __name__ == "__main__":
    stop_cleanly_on_signals()
    sys.exit(main(sys.argv[1:], os.environ))
