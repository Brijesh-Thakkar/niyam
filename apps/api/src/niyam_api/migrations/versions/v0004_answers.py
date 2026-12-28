"""Add the answers, the limits and the two switches (ANS-14, SEC-26 to SEC-29, LAW-05).

No column can hold a question. What the page shows as RBI's words isn't here either: an answer names
paragraphs, and their text is read from the release each time (ANS-12).
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLES = ("switches", "daily_use", "used_tokens", "recent_visitors", "answers")

CREATE_TABLES = """
CREATE TABLE answers (
    answer_id text PRIMARY KEY CHECK (answer_id ~ '^ans_[0-9a-f]{32}$'),
    idempotency_key uuid NOT NULL UNIQUE,
    -- A keyed hash, to notice that a key comes back with another question.
    request_hmac text NOT NULL CHECK (request_hmac ~ '^[0-9a-f]{64}$'),
    entity text NOT NULL,
    as_of date NOT NULL,
    release_id text NOT NULL REFERENCES releases,
    created_at timestamptz NOT NULL,
    neurons_reserved integer NOT NULL CHECK (neurons_reserved >= 0),
    state text NOT NULL CHECK (state IN (
        'queued', 'checking', 'searching', 'writing', 'verifying',
        'answered', 'refused', 'failed', 'limit_reached'
    )),
    reason text,
    finished_at timestamptz,
    shown jsonb,
    evidence jsonb,
    checks jsonb,
    models jsonb,
    prompts jsonb,
    tokens_in integer,
    tokens_out integer,
    neurons double precision,
    ms integer,
    CHECK (
        (finished_at IS NOT NULL) = (state IN ('answered', 'refused', 'failed', 'limit_reached'))
    ),
    CHECK ((reason IS NOT NULL) = (state IN ('refused', 'failed', 'limit_reached'))),
    CHECK (state <> 'answered' OR shown IS NOT NULL)
);
CREATE INDEX ix_answers_created_at ON answers (created_at);

-- One row for each question that a visitor may ask. Deleted after a day.
CREATE TABLE recent_visitors (
    visitor_hmac text NOT NULL CHECK (visitor_hmac ~ '^[0-9a-f]{64}$'),
    asked_at timestamptz NOT NULL
);
CREATE INDEX ix_recent_visitors ON recent_visitors (visitor_hmac, asked_at);
CREATE INDEX ix_recent_visitors_asked_at ON recent_visitors (asked_at);

CREATE TABLE used_tokens (
    token_sha256 text PRIMARY KEY CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
    used_at timestamptz NOT NULL
);
CREATE INDEX ix_used_tokens_used_at ON used_tokens (used_at);

-- One row for each day in UTC, because Cloudflare counts neurons that way.
CREATE TABLE daily_use (
    day date PRIMARY KEY,
    questions integer NOT NULL CHECK (questions >= 0),
    neurons integer NOT NULL CHECK (neurons >= 0)
);

CREATE TABLE switches (
    name text PRIMARY KEY CHECK (name IN ('model_calls', 'rule_text')),
    is_on boolean NOT NULL,
    changed_at timestamptz
);
INSERT INTO switches (name, is_on) VALUES ('model_calls', true), ('rule_text', true);
"""

# What was asked for never changes. Only the owner's role can change a switch.
GRANTS = """
GRANT SELECT, INSERT, DELETE, UPDATE (
    release_id, state, reason, finished_at, shown, evidence, checks, models, prompts, tokens_in,
    tokens_out, neurons, ms
) ON answers TO niyam_api;
GRANT SELECT, INSERT, DELETE ON recent_visitors TO niyam_api;
GRANT INSERT, DELETE, SELECT (used_at) ON used_tokens TO niyam_api;
GRANT SELECT, INSERT, UPDATE (questions, neurons) ON daily_use TO niyam_api;
GRANT SELECT ON switches TO niyam_api;
"""


def upgrade() -> None:
    """Create the tables, and give the API's role only what it needs."""
    op.execute(CREATE_TABLES)
    op.execute(GRANTS)


def downgrade() -> None:
    """Drop everything again."""
    op.execute(f"DROP TABLE {', '.join(TABLES)}")
