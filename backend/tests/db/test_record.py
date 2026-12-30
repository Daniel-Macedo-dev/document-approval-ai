"""The record of changes: what the database itself writes, and whom it names."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Engine, delete, insert, update
from sqlalchemy.exc import ProgrammingError
from sqlmodel import Session, create_engine, text

from app import crud, history
from app.models import ContractTerm, Policy, UserCreate, UserUpdate, WorkCase
from tests.utils.scratch import add_run, alembic, application_url, run_python

LOG = text(
    "SELECT a.verb, a.old_data, a.changed_data, a.transaction_id, t.actor_id "
    "FROM public.activity a "
    "LEFT JOIN public.transaction t ON t.id = a.transaction_id "
    "WHERE a.table_name = :table ORDER BY a.id"
)
NEW_POLICY = text(
    "INSERT INTO policy (id, code, version, title) "
    "VALUES (gen_random_uuid(), :code, '1', 'Test policy')"
)
# Every function, operator, trigger and relation of the schema
SCHEMA_OBJECTS = text("""
    SELECT 'function', oid::regprocedure::text FROM pg_proc
    WHERE pronamespace = 'public'::regnamespace
    UNION ALL SELECT 'operator', oid::regoperator::text FROM pg_operator
    WHERE oprnamespace = 'public'::regnamespace
    UNION ALL SELECT 'trigger', tgrelid::regclass::text || '.' || tgname
    FROM pg_trigger WHERE NOT tgisinternal
    UNION ALL SELECT 'relation', relname::text FROM pg_class
    WHERE relnamespace = 'public'::regnamespace
    ORDER BY 1, 2
""")
# What approval_app may do with each table and sequence, now and with later ones
GRANTS = text("""
    SELECT c.relname, a.privilege_type FROM pg_class c, aclexplode(c.relacl) a
    WHERE a.grantee = 'approval_app'::regrole ORDER BY 1, 2
""")
DEFAULT_GRANTS = text("""
    SELECT d.defaclobjtype::text, a.privilege_type
    FROM pg_default_acl d, aclexplode(d.defaclacl) a
    WHERE a.grantee = 'approval_app'::regrole ORDER BY 1, 2
""")
# Everything in this database that it owns or was granted, default privileges too
OF_THE_APPLICATION = """
    SELECT count(*) FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass
    AND refobjid = 'approval_app'::regrole
    AND dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
"""


def privileges(engine: Engine) -> tuple[list[Any], list[Any]]:
    with engine.connect() as connection:
        return (
            list(connection.execute(GRANTS)),
            list(connection.execute(DEFAULT_GRANTS)),
        )


@pytest.fixture
def application(database: Engine, scratch_url: str) -> Generator[Engine]:  # noqa: ARG001
    """The same migrated database, logged in to as the application."""
    engine = create_engine(application_url(scratch_url))
    yield engine
    engine.dispose()


@contextmanager
def logged_in() -> Generator[str]:
    """A person whose request this is. Yields their id."""
    person = str(uuid.uuid4())
    token = history.actor.set(person)
    try:
        yield person
    finally:
        history.actor.reset(token)


def lines(engine: Engine, table: str) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(LOG, {"table": table}))


def authors(engine: Engine, table: str) -> list[tuple[str, str | None]]:
    return [(line.verb, line.actor_id) for line in lines(engine, table)]


def scalar(engine: Engine, query: str) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query)).scalar_one()


def schema_objects(engine: Engine) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(SCHEMA_OBJECTS))


def stored_data(engine: Engine) -> list[list[Any]]:
    with engine.connect() as connection:
        return [
            list(connection.execute(text(f"SELECT * FROM {table} ORDER BY 1")))
            for table in ('"user"', "document", "work_case", "run", "contract_term")
        ]


def test_a_change_made_straight_in_the_database_is_recorded(database: Engine) -> None:
    with database.begin() as connection:
        connection.execute(NEW_POLICY, {"code": "T-1"})
        connection.execute(text("UPDATE policy SET title = 'Changed'"))
        connection.execute(text("DELETE FROM policy"))

    assert authors(database, "policy") == [
        ("insert", None),
        ("update", None),
        ("delete", None),
    ]


def test_a_write_by_the_application_with_no_person_is_the_platforms(
    database: Engine,
) -> None:
    with Session(database) as session:
        policy = Policy(code="T-1", version="1", title="Test policy")
        session.add(policy)
        session.commit()
        policy.title = "Changed"
        session.commit()
        session.delete(policy)
        session.commit()

    assert authors(database, "policy") == [
        ("insert", "platform"),
        ("update", "platform"),
        ("delete", "platform"),
    ]


def test_a_write_in_bulk_by_the_application_names_its_author_too(
    database: Engine,
) -> None:
    statements = [
        insert(Policy).values(id=uuid.uuid4(), code="T-1", version="1", title="One"),
        update(Policy).values(title="Two"),
        delete(Policy),
    ]
    for statement in statements:
        with Session(database) as session:
            session.execute(statement)
            session.commit()

    person = str(uuid.uuid4())
    token = history.actor.set(person)
    try:
        with Session(database) as session:
            session.execute(
                insert(Policy).values(
                    id=uuid.uuid4(), code="T-2", version="1", title="Theirs"
                )
            )
            session.commit()
    finally:
        history.actor.reset(token)

    assert authors(database, "policy") == [
        ("insert", "platform"),
        ("update", "platform"),
        ("delete", "platform"),
        ("insert", person),
    ]


def test_a_change_that_is_rolled_back_leaves_no_line(database: Engine) -> None:
    with Session(database) as session:
        session.add(Policy(code="T-1", version="1", title="Test policy"))
        session.flush()
        written = session.connection().execute(text("SELECT count(*) FROM activity"))
        assert written.scalar_one() == 1
        session.rollback()

    assert scalar(database, "SELECT count(*) FROM activity") == 0
    assert scalar(database, "SELECT count(*) FROM transaction") == 0


def test_the_log_never_holds_the_password_hash(database: Engine) -> None:
    with Session(database) as session:
        user = crud.create_user(
            session=session,
            user_create=UserCreate(email="ana@example.com", password="first-password"),
        )
        # The hash alone changes: excluded from the log, so no line at all
        crud.update_user(
            session=session,
            db_user=user,
            user_in=UserUpdate(password="second-password"),
        )
        crud.update_user(
            session=session,
            db_user=user,
            user_in=UserUpdate(password="third-password", full_name="Ana Teste"),
        )

    written = lines(database, "user")
    assert [line.verb for line in written] == ["insert", "update"]
    assert written[1].changed_data == {"full_name": "Ana Teste"}
    for line in written:
        everything = f"{line.old_data} {line.changed_data}"
        assert "hashed_password" not in everything
        assert "argon2" not in everything


def test_the_triggers_are_on_the_recorded_tables(database: Engine) -> None:
    query = text(
        "SELECT DISTINCT c.relname FROM pg_trigger t "
        "JOIN pg_class c ON c.oid = t.tgrelid WHERE NOT t.tgisinternal"
    )
    with database.connect() as connection:
        tables = set(connection.execute(query).scalars())

    assert tables == {
        "work_case",
        "document",
        "decision",
        "policy",
        "policy_passage",
        "policy_limit",
        "contract_term",
        "sheet_layout",
        "user",
        "transaction",  # name_own_transaction, which records nothing
    }


def test_a_setting_does_not_switch_the_record_off(database: Engine) -> None:
    with database.begin() as connection:
        connection.execute(text("SET postgresql_audit.enable_versioning = 'false'"))
        connection.execute(NEW_POLICY, {"code": "T-1"})

    assert authors(database, "policy") == [("insert", None)]


def test_temporary_tables_do_not_capture_the_log(database: Engine) -> None:
    with database.begin() as connection:
        for table in ("activity", "transaction"):
            connection.execute(
                text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)")
            )
        # A made-up author, for the trigger to pick up if it looked here
        connection.execute(
            text(
                "INSERT INTO pg_temp.transaction "
                "(id, native_transaction_id, issued_at, actor_id) "
                "VALUES (999999, pg_current_xact_id(), "
                "now() AT TIME ZONE 'UTC', 'someone else')"
            )
        )
        connection.execute(NEW_POLICY, {"code": "T-1"})
        captured = connection.execute(text("SELECT count(*) FROM pg_temp.activity"))
        assert captured.scalar_one() == 0

    assert [line.transaction_id for line in lines(database, "policy")] == [None]


def test_the_function_of_the_triggers_is_not_for_everybody(database: Engine) -> None:
    # Or it could be put on a temporary table, to make up lines
    assert not scalar(
        database,
        "SELECT has_function_privilege("
        "'public', 'public.create_activity()', 'EXECUTE')",
    )


def test_the_record_is_taken_down_and_put_back_over_data(scratch_url: str) -> None:
    alembic(scratch_url, "upgrade", "0003")
    engine = create_engine(scratch_url)
    without_record = schema_objects(engine)
    alembic(scratch_url, "upgrade", "0004")
    without_application = schema_objects(engine)
    alembic(scratch_url, "upgrade", "head")
    with Session(engine) as session:
        run = add_run(session)
        case = session.get_one(WorkCase, run.case_id)
        case.current_run_id = run.id
        session.add(
            ContractTerm(
                case_id=case.id,
                supplier_cnpj="00000014000100",
                contract_number="CT031",
                amendment_number=0,
                valid_from=date(2026, 1, 1),
            )
        )
        session.commit()
    data = stored_data(engine)
    granted = privileges(engine)
    assert all(granted)

    alembic(scratch_url, "downgrade", "0004")
    assert stored_data(engine) == data
    assert privileges(engine) == ([], [])
    assert scalar(engine, OF_THE_APPLICATION) == 0
    assert schema_objects(engine) == without_application  # the trigger is gone

    alembic(scratch_url, "downgrade", "0003")
    assert stored_data(engine) == data
    assert schema_objects(engine) == without_record

    alembic(scratch_url, "upgrade", "head")
    alembic(scratch_url, "check")
    assert stored_data(engine) == data
    assert privileges(engine) == granted
    count = "SELECT count(*) FROM activity"
    recorded = scalar(engine, count)

    alembic(scratch_url, "upgrade", "head")
    assert stored_data(engine) == data
    assert scalar(engine, count) == recorded

    with engine.begin() as connection:
        connection.execute(text("UPDATE work_case SET total = 1"))
    assert authors(engine, "work_case") == [("update", None)]
    engine.dispose()


def test_a_second_start_changes_nothing(scratch_url: str) -> None:
    def start() -> None:
        alembic(scratch_url, "upgrade", "head")
        run_python(scratch_url, "-m", "app.flow.setup")

    start()
    engine = create_engine(scratch_url)
    with Session(engine) as session:
        add_run(session)
        session.commit()

    def everything() -> tuple[Any, ...]:
        count = scalar(engine, "SELECT count(*) FROM activity")
        return privileges(engine), stored_data(engine), count

    first = everything()
    # The tables of the job queue, made after the migrations, are open too
    assert ("procrastinate_jobs", "INSERT") in first[0][0]

    start()

    assert everything() == first
    engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO activity (table_name, verb) VALUES ('policy', 'insert')",
        "UPDATE activity SET verb = 'insert'",
        "DELETE FROM activity",
        "TRUNCATE activity",
        "UPDATE transaction SET actor_id = 'someone else'",
        "DELETE FROM transaction",
        "TRUNCATE transaction CASCADE",
        "INSERT INTO alembic_version VALUES ('0000')",
        "UPDATE alembic_version SET version_num = '0000'",
        "DELETE FROM alembic_version",
        "TRUNCATE alembic_version",
        "TRUNCATE policy CASCADE",
        "DROP TABLE activity",
        "DROP TABLE transaction CASCADE",
        # Or the record could be switched off
        "ALTER TABLE policy DISABLE TRIGGER ALL",
        "DROP TRIGGER audit_trigger_insert ON policy",
        "ALTER TABLE transaction DISABLE TRIGGER name_own_transaction",
        "DROP TRIGGER name_own_transaction ON transaction",
        "DROP FUNCTION create_activity() CASCADE",
        "SELECT audit_table('policy'::regclass, ARRAY['title'])",
        "CREATE OR REPLACE FUNCTION get_setting(setting text, default_value text) "
        "RETURNS text AS $$ SELECT 'false' $$ LANGUAGE sql",
        "SET session_replication_role = 'replica'",
        "SET ROLE postgres",
    ],
)
def test_the_application_user_cannot_rewrite_the_record(
    application: Engine, statement: str
) -> None:
    with application.connect() as connection:
        with pytest.raises(ProgrammingError) as refused:
            connection.execute(text(statement))

    assert isinstance(refused.value.orig, InsufficientPrivilege)


def test_the_application_user_cannot_make_up_a_line(application: Engine) -> None:
    on_its_own_table = text(
        "CREATE TRIGGER made_up AFTER INSERT ON pg_temp.policy "
        "REFERENCING NEW TABLE AS new_table FOR EACH STATEMENT "
        "EXECUTE FUNCTION public.create_activity()"
    )
    with application.connect() as connection:
        connection.execute(text("CREATE TEMP TABLE policy (LIKE public.policy)"))
        with pytest.raises(ProgrammingError) as refused:
            connection.execute(on_its_own_table)

    assert isinstance(refused.value.orig, InsufficientPrivilege)


def test_the_application_user_cannot_switch_the_record_off(
    database: Engine, application: Engine
) -> None:
    with application.begin() as connection:
        connection.execute(text("SET postgresql_audit.enable_versioning = 'false'"))
        connection.execute(NEW_POLICY, {"code": "T-1"})

    assert authors(database, "policy") == [("insert", None)]


def test_temporary_tables_of_the_application_user_do_not_capture_the_log(
    database: Engine, application: Engine
) -> None:
    with application.begin() as connection:
        for table in ("activity", "transaction"):
            connection.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table})"))
        connection.execute(NEW_POLICY, {"code": "T-1"})
        captured = connection.execute(text("SELECT count(*) FROM pg_temp.activity"))
        assert captured.scalar_one() == 0

    assert authors(database, "policy") == [("insert", None)]


def test_the_application_user_cannot_name_the_author_of_a_later_change(
    database: Engine, application: Engine
) -> None:
    # A row for each of the next transactions, under another name
    made_up = text("""
        INSERT INTO transaction (native_transaction_id, issued_at, actor_id)
        SELECT (pg_current_xact_id()::text::bigint + n)::text::xid8,
               now(), 'someone else'
        FROM generate_series(1, 1000) AS n
        ON CONFLICT DO NOTHING
    """)
    with application.begin() as connection:
        connection.execute(made_up)

    with logged_in() as person, Session(application) as session:
        session.add(Policy(code="T-1", version="1", title="Test policy"))
        session.commit()

    assert authors(database, "policy") == [("insert", person)]


def test_the_application_user_writes_as_usual_and_is_named(
    database: Engine, application: Engine
) -> None:
    with logged_in() as person, Session(application) as session:
        policy = Policy(code="T-1", version="1", title="Test policy")
        session.add(policy)
        session.commit()
        policy.title = "Changed"
        session.commit()
        session.delete(policy)
        session.commit()

    assert authors(database, "policy") == [
        ("insert", person),
        ("update", person),
        ("delete", person),
    ]


def test_a_table_made_later_is_open_to_the_application_user(
    database: Engine, application: Engine
) -> None:
    with database.begin() as connection:
        connection.execute(
            text("CREATE TABLE made_later (id bigserial PRIMARY KEY, note text)")
        )

    with application.begin() as connection:
        connection.execute(text("INSERT INTO made_later (note) VALUES ('one')"))
        connection.execute(text("UPDATE made_later SET note = 'two'"))
        written = connection.execute(text("SELECT note FROM made_later"))
        assert written.scalars().all() == ["two"]
        connection.execute(text("DELETE FROM made_later"))

    owned = "SELECT count(*) FROM pg_class WHERE relowner = 'approval_app'::regrole"
    assert scalar(database, owned) == 0
