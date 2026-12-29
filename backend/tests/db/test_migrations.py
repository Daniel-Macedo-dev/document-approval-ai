from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import Engine, inspect
from sqlmodel import Session, create_engine, text

from tests.utils.scratch import add_run, alembic, run_python


def table_names(url: str) -> set[str]:
    engine = create_engine(url)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    return names


def user_table(url: str) -> tuple[list[str], list[str | None]]:
    """The names of the columns and of the checks of the user table."""
    engine = create_engine(url)
    inspector = inspect(engine)
    # Sorted: a column that a downgrade adds again goes to the end of the table
    columns = sorted(column["name"] for column in inspector.get_columns("user"))
    checks = [check["name"] for check in inspector.get_check_constraints("user")]
    engine.dispose()
    return columns, checks


def test_the_migrations_go_down_to_the_user_table_and_back(scratch_url: str) -> None:
    alembic(scratch_url, "upgrade", "0001")
    first = user_table(scratch_url)
    alembic(scratch_url, "upgrade", "head")
    alembic(scratch_url, "downgrade", "0001")
    assert table_names(scratch_url) == {"alembic_version", "user"}
    assert user_table(scratch_url) == first

    alembic(scratch_url, "upgrade", "head")
    alembic(scratch_url, "check")


def test_users_keep_their_powers_through_the_roles_migration(scratch_url: str) -> None:
    alembic(scratch_url, "upgrade", "0002")
    engine = create_engine(scratch_url)
    before = {  # name: is_superuser, role, approval_level
        "boss": (True, "sender", None),
        "boss-approver": (True, "approver", 2),
        # Was the first administrator and was demoted: the role stayed behind
        "demoted": (False, "administrator", None),
        "approver": (False, "approver", None),
        "first": (False, "approver", 1),
        "second": (False, "approver", 2),
        "reviewer": (False, "reviewer", 1),
        "sender": (False, "sender", None),
    }
    insert = text(
        'INSERT INTO "user" (id, email, is_active, is_superuser, hashed_password, '
        "role, approval_level) VALUES "
        "(gen_random_uuid(), :email, true, :superuser, 'x', :role, :level)"
    )
    with engine.begin() as connection:
        for email, (superuser, role, level) in before.items():
            row = {"email": email, "superuser": superuser, "role": role}
            connection.execute(insert, {**row, "level": level})

    def roles() -> dict[str, tuple[str, int | None]]:
        with engine.connect() as connection:
            query = text('SELECT email, role, approval_level FROM "user"')
            rows = connection.execute(query).all()
        return {email: (role, level) for email, role, level in rows}

    expected = {
        "boss": ("administrator", None),
        "boss-approver": ("administrator", None),
        "demoted": ("sender", None),
        "approver": ("sender", None),
        "first": ("approver", 1),
        "second": ("approver", 2),
        "reviewer": ("reviewer", None),
        "sender": ("sender", None),
    }

    alembic(scratch_url, "upgrade", "head")

    assert roles() == expected
    assert "is_superuser" not in user_table(scratch_url)[0]

    alembic(scratch_url, "downgrade", "0002")

    with engine.connect() as connection:
        flags = connection.execute(text('SELECT email, is_superuser FROM "user"')).all()
    assert dict(flags) == {
        name: role == "administrator" for name, (role, _) in expected.items()
    }
    with engine.begin() as connection:  # the old check is back
        connection.execute(
            text("UPDATE \"user\" SET approval_level = 1 WHERE email = 'sender'")
        )

    alembic(scratch_url, "upgrade", "head")

    assert roles() == expected
    engine.dispose()


def test_a_case_is_indexed_by_order_and_by_supplier(database: Engine) -> None:
    indexes = {index["name"] for index in inspect(database).get_indexes("work_case")}

    assert {"ix_work_case_order_number", "ix_work_case_supplier_cnpj"} <= indexes


def test_a_run_with_no_explanation_stores_sql_null(database: Engine) -> None:
    with Session(database) as session:
        add_run(session)
        query = text("SELECT explanation IS NULL FROM run")

        assert session.connection().execute(query).scalar_one()


def test_alembic_ignores_the_tables_of_the_libraries(scratch_url: str) -> None:
    alembic(scratch_url, "upgrade", "head")
    run_python(
        scratch_url,
        "-m",
        "procrastinate",
        "--app=tests.procrastinate_app.app",
        "schema",
        "--apply",
    )
    with PostgresSaver.from_conn_string(
        scratch_url.replace("+psycopg", "")
    ) as checkpointer:
        checkpointer.setup()

    assert {"procrastinate_jobs", "checkpoints"} <= table_names(scratch_url)
    alembic(scratch_url, "check")
