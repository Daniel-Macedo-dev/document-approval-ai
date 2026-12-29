"""The record of changes: what the database itself writes, and whom it names."""

import uuid
from datetime import date
from typing import Any

from sqlalchemy import Engine, delete, insert, update
from sqlmodel import Session, create_engine, text

from app import crud, history
from app.models import ContractTerm, Policy, UserCreate, UserUpdate, WorkCase
from tests.utils.scratch import add_run, alembic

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

    alembic(scratch_url, "downgrade", "0003")
    assert stored_data(engine) == data
    assert schema_objects(engine) == without_record

    alembic(scratch_url, "upgrade", "head")
    alembic(scratch_url, "check")
    assert stored_data(engine) == data
    count = "SELECT count(*) FROM activity"
    recorded = scalar(engine, count)

    alembic(scratch_url, "upgrade", "head")
    assert stored_data(engine) == data
    assert scalar(engine, count) == recorded

    with engine.begin() as connection:
        connection.execute(text("UPDATE work_case SET total = 1"))
    assert authors(engine, "work_case") == [("update", None)]
    engine.dispose()
