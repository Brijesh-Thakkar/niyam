"""Tests for the releases in Postgres (COR-30, COR-31, COR-33). Every page here is invented."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from invented_page import direction, marker, note, p
from local_postgres import DatabaseUrls
from niyam_core.clock import FixedClock
from niyam_corpus.dates import Status, status_now
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES
from niyam_corpus.release import Content, ReleaseError, assemble
from niyam_corpus.releases import Releases

NOW = datetime(2027, 1, 5, tzinfo=UTC)
OLD, NEW = "cb-irac-2025", "cb-irac-2026"
STARTS = "1. These Directions shall come into force with immediate effect."
LATER = "1. These Directions shall come into force with effect from April 1, 2027."
REPLACES = (
    "2. Banks shall continue to be governed by the Reserve Bank of India (Commercial Banks - Asset "
    "Classification) Directions, 2025 until the date of commencement of these Directions. On such "
    "commencement, the said Directions shall stand repealed."
)


def add(store: Originals, name: str, *texts: str, notes: str = "", days: int = 0) -> None:
    kept = PAGES[name]
    body = direction(kept.entity, kept.topic, name[-4:], p(*texts), notes=notes)
    store.add_by_hand(kept, body, NOW + timedelta(days=days))


@pytest.fixture
def store(tmp_path: Path) -> Originals:
    store = Originals(tmp_path / "originals")
    add(store, OLD, STARTS, f"2. {marker(1)}Five", "(1) One", notes=note(1, "A remark"))
    add(store, NEW, LATER, REPLACES)
    return store


@pytest.fixture
def engine(database: DatabaseUrls) -> Iterator[Engine]:
    engine = create_engine(database.owner, poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def releases(engine: Engine) -> Releases:
    return Releases(engine, FixedClock(NOW))


def build(releases: Releases, store: Originals) -> str:
    return releases.build(lambda: assemble(store, [OLD, NEW]))


def publish(releases: Releases, store: Originals) -> str:
    name = build(releases, store)
    releases.approve(name, name)
    releases.publish(name)
    return name


def states(releases: Releases) -> dict[str, str]:
    return {release.name: release.state.value for release in releases.all()}


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


def test_a_release_goes_from_candidate_to_live(releases: Releases, store: Originals) -> None:
    name = build(releases, store)

    assert name == "2027.01"
    assert (states(releases), releases.live()) == ({name: "candidate"}, None)
    releases.approve(name, name)
    assert releases.live() is None
    releases.publish(name)
    assert (states(releases), releases.live()) == ({name: "live"}, name)
    found = releases.get(name)
    assert (found.approved_at, found.first_live_at) == (NOW, NOW)
    assert found.review
    assert [one["page"] for one in found.review["directions"]] == [OLD, NEW]


def test_the_rules_switch_on_a_fake_clock_without_a_restart(
    releases: Releases, store: Originals
) -> None:
    name = publish(releases, store)
    (old,), (new,) = releases.find(name, f"{OLD}/2(1)"), releases.find(name, f"{NEW}/2")

    assert (old.version.text, old.number) == ("(1) One", 1)
    assert old.version.headings == ("Chapter I \N{EN DASH} Books", "A. Lending")
    assert old.title.endswith("(Commercial Banks - Asset Classification) Directions, 2025")
    last_second = FixedClock(datetime(2027, 3, 31, 18, 29, 59, tzinfo=UTC))
    midnight = FixedClock(datetime(2027, 3, 31, 18, 30, tzinfo=UTC))
    seen = [
        [status_now(one.version.dates, clock) for one in (old, new)]
        for clock in (last_second, midnight)
    ]
    assert seen == [[Status.IN_FORCE, Status.FUTURE], [Status.REPEALED, Status.IN_FORCE]]
    assert releases.find(name, "cb-irac-2025/9") == []


def test_the_footnotes_are_kept_as_data(
    releases: Releases, store: Originals, engine: Engine
) -> None:
    build(releases, store)

    with engine.connect() as connection:
        (row,) = connection.execute(text("SELECT number, text_exact, places FROM footnotes"))
    assert tuple(row) == ("1", "A remark", [f"{OLD}/2"])


def test_the_next_release_reuses_what_did_not_change(
    releases: Releases, store: Originals, engine: Engine
) -> None:
    first = publish(releases, store)
    rows = count(engine, "paragraph_versions")
    assert build(releases, store) == "2027.02"
    assert count(engine, "paragraph_versions") == rows

    add(store, OLD, STARTS, "2. Five", "(1) Two", days=1)
    third = build(releases, store)

    # The citation in an old answer still finds the same words (COR-24).
    (then,), (now,) = releases.find(first, f"{OLD}/2(1)"), releases.find(third, f"{OLD}/2(1)")
    assert (then.version.text, then.number) == ("(1) One", 1)
    assert (now.version.text, now.version.dates.valid_from) == ("(1) Two", None)
    assert now.number > then.number


def test_only_a_person_who_types_the_name_can_approve(releases: Releases, store: Originals) -> None:
    name = build(releases, store)

    for typed in ("", "yes", "2027.02"):
        with pytest.raises(ReleaseError, match="nothing was approved"):
            releases.approve(name, typed)
    with pytest.raises(ReleaseError, match="is candidate, not approved"):
        releases.publish(name)
    assert states(releases) == {name: "candidate"}


def test_steps_that_are_not_allowed(releases: Releases, store: Originals) -> None:
    with pytest.raises(ReleaseError, match="no release is live"):
        releases.rollback()
    with pytest.raises(ReleaseError, match=r"there is no release 2027\.01"):
        releases.publish("2027.01")
    with pytest.raises(ReleaseError, match="there is no release x"):
        releases.approve("x", "x")
    name = publish(releases, store)
    with pytest.raises(ReleaseError, match="is live, so it can't become approved"):
        releases.approve(name, name)
    with pytest.raises(ReleaseError, match="is live, not approved"):
        releases.publish(name)
    with pytest.raises(ReleaseError, match=r"no release before 2027\.01"):
        releases.rollback()


def test_an_older_release_is_not_published_over_a_newer_one(
    releases: Releases, store: Originals
) -> None:
    first, second = build(releases, store), build(releases, store)
    for name in (first, second):
        releases.approve(name, name)
    releases.publish(second)

    with pytest.raises(ReleaseError, match="is newer than"):
        releases.publish(first)


def test_a_rollback_moves_the_pointer_back_and_forward(
    releases: Releases, store: Originals
) -> None:
    first, second, third, fourth = (publish(releases, store) for _ in range(4))

    assert releases.online() == [fourth, third, second]
    assert releases.rollback() == third
    assert releases.live() == third
    assert states(releases) == {
        fourth: "retired",
        third: "live",
        second: "retired",
        first: "retired",
    }
    assert releases.rollback(fourth) == fourth
    assert releases.live() == fourth
    for name in (first, fourth):  # too old, and live already
        with pytest.raises(ReleaseError, match=r"isn't one of: 2027\.03, 2027\.02"):
            releases.rollback(name)


@pytest.mark.parametrize("step", ["publish", "rollback"])
def test_a_step_that_fails_halfway_changes_nothing(
    releases: Releases, store: Originals, engine: Engine, step: str
) -> None:
    first, second = publish(releases, store), publish(releases, store)
    third = build(releases, store)
    releases.approve(third, third)
    before = releases.all()
    with engine.begin() as connection:
        # The last statement of the step fails, after both states were changed.
        connection.execute(
            text(
                "CREATE TRIGGER fail BEFORE UPDATE ON live_release"
                " FOR EACH ROW EXECUTE FUNCTION refuse_change()"
            )
        )

    with pytest.raises(DBAPIError, match="never changes"):
        releases.publish(third) if step == "publish" else releases.rollback()

    assert releases.all() == before
    assert releases.live() == second
    assert states(releases)[first] == "retired"


def test_a_build_that_fails_is_rejected_and_leaves_nothing(
    releases: Releases, store: Originals, engine: Engine
) -> None:
    def broken() -> Content:
        raise ReleaseError("broken")

    with pytest.raises(ReleaseError, match="broken"):
        releases.build(broken)
    content = assemble(store, [OLD, NEW])
    twice = Content(content.versions * 2, content.snapshots, content.manifest, content.review)
    with pytest.raises(DBAPIError):
        releases.build(lambda: twice)

    assert states(releases) == {"2027.02": "rejected", "2027.01": "rejected"}
    assert count(engine, "paragraph_versions") == 0
    assert build(releases, store) == "2027.03"


def test_a_release_that_was_tampered_with_is_refused(
    releases: Releases, store: Originals, engine: Engine
) -> None:
    name = build(releases, store)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE paragraph_versions DISABLE TRIGGER never_changes"))
        connection.execute(text("UPDATE paragraph_versions SET text_exact = 'x' WHERE version = 1"))

    with pytest.raises(ReleaseError, match="doesn't match its manifest"):
        releases.approve(name, name)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE releases DISABLE TRIGGER guard"))
        connection.execute(text("UPDATE releases SET manifest = '{}'"))
    with pytest.raises(ReleaseError, match="doesn't match its manifest"):
        releases.approve(name, name)
    assert states(releases) == {name: "candidate"}


def test_the_names_start_again_each_year(engine: Engine, store: Originals) -> None:
    # 1 January starts at 18:30 UTC the day before.
    first = Releases(engine, FixedClock(datetime(2027, 12, 31, 18, 29, tzinfo=UTC)))
    second = Releases(engine, FixedClock(datetime(2027, 12, 31, 18, 30, tzinfo=UTC)))

    assert [build(one, store) for one in (first, first, second)] == [
        "2027.01",
        "2027.02",
        "2028.01",
    ]


def test_the_api_can_read_the_live_release(
    releases: Releases, store: Originals, database: DatabaseUrls
) -> None:
    publish(releases, store)
    name = publish(releases, store)
    engine = create_engine(database.api, poolclass=NullPool)
    reader = Releases(engine, FixedClock(NOW))

    assert reader.live() == name
    (found,) = reader.find(name, f"{OLD}/2")
    assert found.version.dates.valid_to == date(2027, 4, 1)
    with pytest.raises(DBAPIError, match="permission denied"):
        reader.rollback()
