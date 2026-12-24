"""Add the rules, their versions and the releases (COR-30, COR-31). The API may only read them.

The database itself refuses to change a stored text or a finished release, whatever the code does.
Nothing here says which status a paragraph has: that is worked out from its dates (COR-23).
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# From the last to the first, so that each can be dropped before the one it refers to.
TABLES = (
    "live_release",
    "release_items",
    "releases",
    "footnotes",
    "paragraph_versions",
    "paragraphs",
    "instruments",
)
NEVER_CHANGED = ("instruments", "paragraphs", "paragraph_versions", "footnotes")

CREATE_TABLES = r"""
-- One row for each original of a Direction. updated_as_on is information, never a legal date.
CREATE TABLE instruments (
    instrument_id text NOT NULL,
    original_sha256 text NOT NULL CHECK (original_sha256 ~ '^[0-9a-f]{64}$'),
    entity text NOT NULL,
    topic text NOT NULL,
    title text NOT NULL,
    reference text NOT NULL,
    address text NOT NULL,
    issued_on date,
    updated_as_on date,
    fetched_at timestamptz NOT NULL,
    PRIMARY KEY (instrument_id, original_sha256)
);

CREATE TABLE paragraphs (
    paragraph_id text PRIMARY KEY,
    instrument_id text NOT NULL,
    parent_id text REFERENCES paragraphs,
    CHECK (starts_with(paragraph_id, instrument_id || '/')),
    CHECK (starts_with(paragraph_id, parent_id))
);
CREATE INDEX ix_paragraphs_parent_id ON paragraphs (parent_id);

CREATE TABLE paragraph_versions (
    paragraph_id text NOT NULL REFERENCES paragraphs,
    version integer NOT NULL CHECK (version > 0),
    instrument_id text NOT NULL,
    original_sha256 text NOT NULL,
    kind text NOT NULL,
    headings jsonb NOT NULL,
    text_exact text NOT NULL,
    text_search text NOT NULL,
    valid_from date,
    from_basis jsonb,
    valid_to date,
    to_basis jsonb,
    known_from timestamptz NOT NULL,
    known_to timestamptz,
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (paragraph_id, version),
    UNIQUE (paragraph_id, content_sha256),
    FOREIGN KEY (instrument_id, original_sha256) REFERENCES instruments,
    CHECK (starts_with(paragraph_id, instrument_id || '/')),
    CHECK (valid_from < valid_to),
    CHECK (known_from < known_to),
    CHECK (valid_from IS NULL OR from_basis IS NOT NULL),
    CHECK ((valid_to IS NULL) = (to_basis IS NULL))
);

CREATE TABLE footnotes (
    instrument_id text NOT NULL,
    original_sha256 text NOT NULL,
    position integer NOT NULL,
    number text NOT NULL,
    text_exact text NOT NULL,
    change text,
    printed_date text,
    amendment_title text,
    amendment_address text,
    places jsonb NOT NULL,
    PRIMARY KEY (instrument_id, original_sha256, position),
    FOREIGN KEY (instrument_id, original_sha256) REFERENCES instruments
);

CREATE TABLE releases (
    release_id text PRIMARY KEY CHECK (release_id ~ '^\d{4}\.\d{2}$'),
    state text NOT NULL CHECK (
        state IN ('building', 'candidate', 'approved', 'live', 'retired', 'rejected')
    ),
    manifest jsonb,
    manifest_sha256 text CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    review jsonb,
    created_at timestamptz NOT NULL,
    approved_at timestamptz,
    first_live_at timestamptz,
    CHECK (
        state IN ('building', 'rejected')
        OR num_nulls(manifest, manifest_sha256, review) = 0
    ),
    CHECK (state NOT IN ('approved', 'live', 'retired') OR approved_at IS NOT NULL),
    CHECK (state NOT IN ('live', 'retired') OR first_live_at IS NOT NULL)
);
CREATE UNIQUE INDEX only_one_live_release ON releases (state) WHERE state = 'live';

CREATE TABLE release_items (
    release_id text NOT NULL REFERENCES releases,
    paragraph_id text NOT NULL,
    version integer NOT NULL,
    PRIMARY KEY (release_id, paragraph_id, version),
    FOREIGN KEY (paragraph_id, version) REFERENCES paragraph_versions
);
CREATE INDEX ix_release_items_paragraph ON release_items (paragraph_id, version);

-- At most one row: the release that visitors see.
CREATE TABLE live_release (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    release_id text NOT NULL REFERENCES releases
);
"""

REFUSE_CHANGE = """
CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% never changes', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END
$$
"""

GUARD_ITEMS = """
CREATE FUNCTION guard_release_items() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM releases WHERE release_id = NEW.release_id AND state = 'building'
    ) THEN
        RAISE EXCEPTION 'release % is not being built', NEW.release_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$
"""

GUARD_RELEASES = """
CREATE FUNCTION guard_releases() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state <> 'building' AND (
        (OLD.release_id, OLD.manifest, OLD.manifest_sha256, OLD.review, OLD.created_at)
        IS DISTINCT FROM
        (NEW.release_id, NEW.manifest, NEW.manifest_sha256, NEW.review, NEW.created_at)
    ) THEN
        RAISE EXCEPTION 'release % never changes', OLD.release_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    """Create the tables, what protects them, and the API role's right to read them."""
    op.execute(CREATE_TABLES)
    for function in (REFUSE_CHANGE, GUARD_ITEMS, GUARD_RELEASES):
        op.execute(function)
    for table in NEVER_CHANGED:
        _refuse(table, "UPDATE OR DELETE")
    _refuse("release_items", "UPDATE OR DELETE")
    _refuse("releases", "DELETE")
    op.execute(
        "CREATE TRIGGER guard BEFORE INSERT ON release_items"
        " FOR EACH ROW EXECUTE FUNCTION guard_release_items()"
    )
    op.execute(
        "CREATE TRIGGER guard BEFORE UPDATE ON releases"
        " FOR EACH ROW EXECUTE FUNCTION guard_releases()"
    )
    op.execute(f"GRANT SELECT ON {', '.join(TABLES)} TO niyam_api")


def downgrade() -> None:
    """Drop everything again."""
    op.execute(f"DROP TABLE {', '.join(TABLES)}")
    op.execute("DROP FUNCTION refuse_change, guard_release_items, guard_releases")


def _refuse(table: str, changes: str) -> None:
    op.execute(
        f"CREATE TRIGGER never_changes BEFORE {changes} ON {table}"
        " FOR EACH ROW EXECUTE FUNCTION refuse_change()"
    )
    op.execute(
        f"CREATE TRIGGER never_emptied BEFORE TRUNCATE ON {table}"
        " FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
    )
