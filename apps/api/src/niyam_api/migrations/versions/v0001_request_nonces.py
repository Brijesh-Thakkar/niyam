"""Add request_nonces, and the API role with only the rights it needs (SEC-05, SEC-19)."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Roles belong to the whole server, not to one database, so the role may already exist.
# It is created without a password and can't sign in until an operator sets one.
CREATE_API_ROLE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'niyam_api') THEN
        CREATE ROLE niyam_api NOLOGIN;
    END IF;
END
$$
"""

# By default every role can create temporary tables, so take that right away too.
CHANGE_TEMPORARY_RIGHT = """
DO $$
BEGIN
    EXECUTE format('{change}', current_database());
END
$$
"""


def upgrade() -> None:
    """Create the table and the API role's rights."""
    op.create_table(
        "request_nonces",
        sa.Column("nonce", sa.String(32), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_request_nonces_expires_at", "request_nonces", ["expires_at"])

    op.execute(CREATE_API_ROLE)
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute(CHANGE_TEMPORARY_RIGHT.format(change="REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC"))
    # INSERT stores a nonce. DELETE removes old ones, and finds them by expires_at.
    op.execute("GRANT INSERT, DELETE, SELECT (expires_at) ON request_nonces TO niyam_api")


def downgrade() -> None:
    """Drop the table. The role stays, because other databases on the server may use it."""
    op.drop_table("request_nonces")
    op.execute(CHANGE_TEMPORARY_RIGHT.format(change="GRANT TEMPORARY ON DATABASE %I TO PUBLIC"))
