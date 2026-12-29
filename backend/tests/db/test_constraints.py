"""What the database itself refuses."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import CheckConstraint, Engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, text

from app.models import CheckResult, ContractTerm, Decision
from app.statuses import Action, CheckOutcome, DocumentType, Rule
from tests.utils.scratch import add_case, add_run, add_user


def test_every_check_of_the_models_is_in_the_database(database: Engine) -> None:
    tables = SQLModel.metadata.tables.values()
    named = {
        (table.name, constraint.name)
        for table in tables
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    inspector = inspect(database)

    assert named == {
        (table.name, check["name"])
        for table in tables
        for check in inspector.get_check_constraints(table.name)
    }


def test_a_check_result_outside_the_three_outcomes_is_refused(
    database: Engine,
) -> None:
    insert = text(
        "INSERT INTO check_result (id, run_id, rule, findings, result) "
        "VALUES (:id, :run_id, :rule, '[{}]', :result)"
    )
    with Session(database) as session:
        run_id = add_run(session).id
        row = {"id": uuid.uuid4(), "run_id": run_id, "rule": "K1", "result": "pass"}
        session.connection().execute(insert, row)

        row = {"id": uuid.uuid4(), "run_id": run_id, "rule": "K2", "result": "maybe"}
        with pytest.raises(IntegrityError, match="ck_check_result_result"):
            session.connection().execute(insert, row)


def test_a_check_result_with_no_finding_is_refused(database: Engine) -> None:
    with Session(database) as session:
        session.add(
            CheckResult(
                run_id=add_run(session).id,
                rule=Rule.K1,
                result=CheckOutcome.pass_,
                findings=[],
            )
        )
        with pytest.raises(IntegrityError, match="ck_check_result_findings"):
            session.commit()


def test_a_run_status_outside_the_four_is_refused(database: Engine) -> None:
    with Session(database) as session:
        add_run(session)
        with pytest.raises(IntegrityError, match="ck_run_status"):
            session.connection().execute(text("UPDATE run SET status = 'paused'"))


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("role = 'root'", "ck_user_role"),
        ("approval_level = 3", "ck_user_approval_level"),
        ("approval_level = 1", "ck_user_approval_level"),  # a sender has none
        ("role = 'approver'", "ck_user_approval_level"),
        ("role = 'approver', approval_level = 0", "ck_user_approval_level"),
        ("role = 'approver', approval_level = 3", "ck_user_approval_level"),
        ("role = 'reviewer', approval_level = 1", "ck_user_approval_level"),
        ("role = 'administrator', approval_level = 2", "ck_user_approval_level"),
    ],
)
def test_a_user_outside_the_roles_and_levels_is_refused(
    database: Engine, assignment: str, constraint: str
) -> None:
    with Session(database) as session:
        add_user(session)
        with pytest.raises(IntegrityError, match=constraint):
            session.connection().execute(text(f'UPDATE "user" SET {assignment}'))


@pytest.mark.parametrize("level", [1, 2])
def test_an_approver_has_level_one_or_two(database: Engine, level: int) -> None:
    with Session(database) as session:
        add_user(session)
        session.connection().execute(
            text(f"UPDATE \"user\" SET role = 'approver', approval_level = {level}")
        )
        session.commit()


@pytest.mark.parametrize(("item", "price"), [("P-204", None), (None, "118.00")])
def test_a_contract_term_has_both_an_item_and_a_price_or_neither(
    database: Engine, item: str | None, price: str | None
) -> None:
    with Session(database) as session:
        session.add(
            ContractTerm(
                case_id=add_case(session, DocumentType.contract).id,
                supplier_cnpj="00000014000100",
                contract_number="CT031",
                amendment_number=0,
                item=item,
                max_price=None if price is None else Decimal(price),
                valid_from=date(2026, 1, 1),
            )
        )
        with pytest.raises(IntegrityError, match="ck_contract_term_item_price"):
            session.commit()


def test_a_user_who_made_a_decision_cannot_be_deleted(database: Engine) -> None:
    with Session(database) as session:
        case = add_case(session)
        person = add_user(session)
        session.add(
            Decision(
                case_id=case.id,
                action=Action.approve,
                person_id=person.id,
                seen_fingerprint="0" * 64,
            )
        )
        session.commit()

        session.delete(person)
        with pytest.raises(IntegrityError, match="decision_person_id_fkey"):
            session.commit()


def test_every_reference_to_a_user_restricts_deletion() -> None:
    references = {
        f"{key.parent.table.name}.{key.parent.name}": key.ondelete
        for table in SQLModel.metadata.tables.values()
        for key in table.foreign_keys
        if key.target_fullname == "user.id"
    }

    assert references == dict.fromkeys(
        [
            "document.uploaded_by",
            "decision.person_id",
            "denied_attempt.person_id",
            "sheet_layout.confirmed_by",
        ],
        "RESTRICT",
    )
