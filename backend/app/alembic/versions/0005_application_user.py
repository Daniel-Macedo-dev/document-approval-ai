"""the application's own database user

The API and the worker log in as approval_app. It owns nothing, so it cannot
switch off or rewrite the record of changes. Autogenerate does not see roles,
privileges, functions or triggers, so they are written by hand.

Revision ID: 0005
Revises: 0004

"""

import os

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def run(statement: str) -> None:
    op.execute(sa.text(statement))


def create_application_user() -> None:
    password = os.environ.get("APP_DB_PASSWORD")
    if not password:
        raise RuntimeError("APP_DB_PASSWORD is not set, see .env.example")
    # A role belongs to the whole server: another database may have made it
    run("""
        DO $$ BEGIN
            CREATE ROLE approval_app;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
    """)
    # ALTER ROLE takes no parameter, so the password goes in through a setting of
    # this transaction and is quoted by the database
    query = sa.text("SELECT set_config('approval.password', :password, true)")
    op.execute(query.bindparams(password=password))
    run("""
        DO $$ BEGIN
            EXECUTE 'ALTER ROLE approval_app LOGIN PASSWORD '
                || quote_literal(current_setting('approval.password'));
        END $$
    """)
    # It keeps EXECUTE on get_setting(), which every role has: the triggers call
    # it with the rights of who writes
    for statement in (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public"
        " TO approval_app",
        "GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO approval_app",
        # Only the trigger writes the lines of the record, and none is changed
        "REVOKE INSERT, UPDATE, DELETE ON activity FROM approval_app",
        "REVOKE USAGE ON SEQUENCE activity_id_seq FROM approval_app",
        "REVOKE UPDATE, DELETE ON transaction FROM approval_app",
        "REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM approval_app",
        # What the owner makes later, such as the tables of the job queue and of
        # the graph checkpoints
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
        " GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO approval_app",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
        " GRANT USAGE ON SEQUENCES TO approval_app",
    ):
        run(statement)

    # A line of the record takes its author from the row of transaction with the
    # id of its transaction. The application inserts rows there, so the database
    # names the transaction: or a row made up for a later one would name its author
    run("""
        CREATE FUNCTION name_own_transaction() RETURNS trigger AS $$
        BEGIN
            NEW.native_transaction_id := pg_catalog.pg_current_xact_id();
            RETURN NEW;
        END $$ LANGUAGE plpgsql
    """)
    run("""
        CREATE TRIGGER name_own_transaction BEFORE INSERT ON transaction
        FOR EACH ROW EXECUTE FUNCTION name_own_transaction()
    """)


def upgrade() -> None:
    create_application_user()


def downgrade() -> None:
    run("DROP TRIGGER name_own_transaction ON transaction")
    run("DROP FUNCTION name_own_transaction()")
    # Takes away every right in this database, the default privileges too. The
    # role stays: it belongs to the whole server
    run("DROP OWNED BY approval_app")
