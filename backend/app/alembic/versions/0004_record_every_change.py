"""record every change

The database records changes itself, with PostgreSQL-Audit. Autogenerate does
not see functions, operators or triggers, so they are written by hand.

Revision ID: 0004
Revises: 0003

"""

import sqlalchemy as sa
from alembic import op
from postgresql_audit.base import XID8, VersioningManager
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

AUDITED = (
    "work_case",
    "document",
    "decision",
    "policy",
    "policy_passage",
    "policy_limit",
    "contract_term",
    "sheet_layout",
)


def run(statement: str) -> None:
    op.execute(sa.text(statement))


def create_tables() -> None:
    op.create_table(
        "transaction",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("native_transaction_id", XID8()),
        sa.Column("issued_at", sa.DateTime()),
        sa.Column("client_addr", postgresql.INET()),
        sa.Column("actor_id", sa.Text()),
        sa.UniqueConstraint(
            "native_transaction_id", name="transaction_unique_native_tx_id"
        ),
    )
    op.create_table(
        "activity",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("schema_name", sa.Text()),
        sa.Column("table_name", sa.Text()),
        sa.Column("relid", sa.Integer()),
        sa.Column("issued_at", sa.DateTime()),
        sa.Column("native_transaction_id", XID8()),
        sa.Column("verb", sa.Text()),
        sa.Column("old_data", postgresql.JSONB(), server_default="{}"),
        sa.Column("changed_data", postgresql.JSONB(), server_default="{}"),
        sa.Column("transaction_id", sa.BigInteger(), sa.ForeignKey("transaction.id")),
    )
    op.create_index(
        "ix_activity_native_transaction_id", "activity", ["native_transaction_id"]
    )


def create_triggers() -> None:
    manager = VersioningManager()
    for template in (
        "jsonb_change_key_name.sql",
        "create_activity_stmt_level.sql",
        "audit_table_stmt_level.sql",
        "operators.sql",
    ):
        run(manager.render_tmpl(template))

    # Three doors of the library to close before the triggers exist.
    # Any user could SET postgresql_audit.enable_versioning = 'false':
    run("""
        CREATE OR REPLACE FUNCTION get_setting(setting text, default_value text)
        RETURNS text AS $$ SELECT default_value $$ LANGUAGE sql
    """)
    # A temporary table is searched first unless pg_temp is named, and last:
    run(
        "ALTER FUNCTION create_activity() SET search_path = pg_catalog, public, pg_temp"
    )
    # Anyone could put this SECURITY DEFINER function on a temporary table of
    # their own and make up lines. Triggers that exist fire without the right:
    run("REVOKE EXECUTE ON FUNCTION create_activity() FROM PUBLIC")

    for table in AUDITED:
        run(f"SELECT audit_table('{table}'::regclass)")
    run("""SELECT audit_table('"user"'::regclass, ARRAY['hashed_password'])""")


def upgrade() -> None:
    create_tables()
    create_triggers()


def downgrade() -> None:
    run("DROP FUNCTION create_activity() CASCADE")  # takes the triggers with it
    run("DROP FUNCTION audit_table(regclass)")
    run("DROP FUNCTION audit_table(regclass, text[])")
    run("DROP FUNCTION get_setting(text, text)")
    run("DROP FUNCTION jsonb_change_key_name(jsonb, text, text)")
    run("DROP OPERATOR - (jsonb, jsonb)")
    run("DROP FUNCTION jsonb_subtract(jsonb, jsonb)")
    op.drop_table("activity")
    op.drop_table("transaction")
