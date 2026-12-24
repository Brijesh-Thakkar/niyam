"""Add the pieces, vectors and links that search needs (COR-15, COR-30). The API may only read them.

Like the rules, they never change, and a release takes them only while it is being built.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# From the last to the first, so that each can be dropped before the one it refers to.
TABLES = ("release_links", "release_pieces", "vectors", "pieces")

CREATE_TABLES = """
-- A part of a paragraph's text that is small enough to search. The header is made by code.
CREATE TABLE pieces (
    piece_sha256 text PRIMARY KEY CHECK (piece_sha256 ~ '^[0-9a-f]{64}$'),
    paragraph_id text NOT NULL,
    version integer NOT NULL,
    version_sha256 text NOT NULL,
    position integer NOT NULL CHECK (position > 0),
    header text NOT NULL CHECK (header <> ''),
    table_heading text NOT NULL,
    text_exact text NOT NULL CHECK (text_exact <> ''),
    covers jsonb NOT NULL,
    FOREIGN KEY (paragraph_id, version) REFERENCES paragraph_versions,
    FOREIGN KEY (paragraph_id, version_sha256)
        REFERENCES paragraph_versions (paragraph_id, content_sha256)
);
CREATE INDEX ix_pieces_paragraph ON pieces (paragraph_id, version);

CREATE TABLE vectors (
    model text NOT NULL,
    text_sha256 text NOT NULL CHECK (text_sha256 ~ '^[0-9a-f]{64}$'),
    embedding halfvec(1024) NOT NULL,
    PRIMARY KEY (model, text_sha256)
);

CREATE TABLE release_pieces (
    release_id text NOT NULL REFERENCES releases,
    piece_sha256 text NOT NULL REFERENCES pieces,
    model text NOT NULL,
    text_sha256 text NOT NULL,
    PRIMARY KEY (release_id, piece_sha256),
    FOREIGN KEY (model, text_sha256) REFERENCES vectors
);

-- A reference without a target was printed, but names no paragraph that we are sure of.
CREATE TABLE release_links (
    release_id text NOT NULL REFERENCES releases,
    place integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('reference', 'definition')),
    paragraph_id text NOT NULL,
    version integer NOT NULL,
    version_sha256 text NOT NULL,
    printed text NOT NULL,
    target_id text REFERENCES paragraphs,
    PRIMARY KEY (release_id, place),
    FOREIGN KEY (release_id, paragraph_id, version) REFERENCES release_items,
    CHECK (kind = 'reference' OR target_id IS NOT NULL)
);
"""


def upgrade() -> None:
    """Create the tables, what protects them, and the API role's right to read them."""
    # Neon lets its owner role add pgvector. Elsewhere a superuser adds it first, and then this
    # does nothing.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(CREATE_TABLES)
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER never_changes BEFORE UPDATE OR DELETE ON {table}"
            " FOR EACH ROW EXECUTE FUNCTION refuse_change()"
        )
        op.execute(
            f"CREATE TRIGGER never_emptied BEFORE TRUNCATE ON {table}"
            " FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
        )
    for table in ("release_pieces", "release_links"):
        op.execute(
            f"CREATE TRIGGER guard BEFORE INSERT ON {table}"
            " FOR EACH ROW EXECUTE FUNCTION guard_release_items()"
        )
    op.execute(f"GRANT SELECT ON {', '.join(TABLES)} TO niyam_api")


def downgrade() -> None:
    """Drop everything again, except pgvector, which can belong to a superuser."""
    op.execute(f"DROP TABLE {', '.join(TABLES)}")
