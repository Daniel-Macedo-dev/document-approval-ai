import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, func, select, text

from app import crud
from app.api.deps import CurrentUser, SessionDep, get_current_user, login_problem
from app.api.permissions import refuse
from app.api.refusal import RefusalRoute, Refused
from app.core.security import get_password_hash, verify_password
from app.history import manager
from app.models import (
    Message,
    UpdatePassword,
    User,
    UserCreate,
    UserUpdate,
    UserUpdateMe,
)
from app.schemas.errors import RefusalCode
from app.schemas.users import UserPublic, UsersPublic
from app.statuses import Role

# Who may call each route is in app.api.permissions
router = APIRouter(
    prefix="/users",
    tags=["users"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
)

# Any number that no other advisory lock of this database uses
ADMINISTRATORS_LOCK = 7_301_002


def _lock_administrators(session: SessionDep, request: Request, person: User) -> None:
    """Holds the active administrators until the change is committed, and checks
    that the person still is one, so that of two administrators who switch each
    other off at the same time, one stays. Nobody can remove their own account
    from them, so there is always one left.
    """
    # One such change at a time: with the row locks alone, three at the same
    # moment can deadlock. A delete holds the lock of a decision (1) by now, so
    # that one is never taken after this one.
    session.connection().execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": ADMINISTRATORS_LOCK}
    )
    person_id = person.id
    administrators = session.exec(
        select(User.id)
        .where(User.role == Role.administrator, col(User.is_active))
        .order_by(col(User.id))
        .with_for_update()
    ).all()
    if person_id in administrators:
        return
    current = session.get(User, person_id, populate_existing=True)
    if current is None:  # deleted meanwhile: there is nobody to record
        raise login_problem("Could not validate credentials")
    refuse(session, request, current)


def _has_history() -> Refused:
    return Refused(
        RefusalCode.has_history,
        "This user has history and cannot be deleted. Switch the account off.",
    )


@router.get("/", response_model=UsersPublic)
def read_users(session: SessionDep, skip: int = 0, limit: int = 100) -> Any:
    """
    Retrieve users.
    """

    count_statement = select(func.count()).select_from(User)
    count = session.exec(count_statement).one()

    statement = (
        select(User).order_by(col(User.created_at).desc()).offset(skip).limit(limit)
    )
    users = session.exec(statement).all()

    users_public = [UserPublic.model_validate(user) for user in users]
    return UsersPublic(data=users_public, count=count)


@router.post("/", response_model=UserPublic)
def create_user(*, session: SessionDep, user_in: UserCreate) -> Any:
    """
    Create new user.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )

    user = crud.create_user(session=session, user_create=user_in)
    return user


@router.patch("/me", response_model=UserPublic)
def update_user_me(
    *, session: SessionDep, user_in: UserUpdateMe, current_user: CurrentUser
) -> Any:
    """
    Update own user.
    """

    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
    user_data = user_in.model_dump(exclude_unset=True)
    current_user.sqlmodel_update(user_data)
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return current_user


@router.patch("/me/password", response_model=Message)
def update_password_me(
    *, session: SessionDep, body: UpdatePassword, current_user: CurrentUser
) -> Any:
    """
    Update own password.
    """
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    hashed_password = get_password_hash(body.new_password)
    current_user.hashed_password = hashed_password
    session.add(current_user)
    session.commit()
    return Message(message="Password updated successfully")


@router.get("/me", response_model=UserPublic)
def read_user_me(current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    return current_user


@router.get("/{user_id}", response_model=UserPublic)
def read_user_by_id(
    user_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    """
    Get a specific user by id.
    """
    user = session.get(User, user_id)
    if user == current_user:
        return user
    if current_user.role != Role.administrator:
        refuse(session, request, current_user)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch("/{user_id}", response_model=UserPublic)
def update_user(
    *,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    user_in: UserUpdate,
) -> Any:
    """
    Update a user.
    """

    _lock_administrators(session, request, current_user)
    db_user = session.get(User, user_id, populate_existing=True)
    if not db_user:
        raise HTTPException(
            status_code=404,
            detail="The user with this id does not exist in the system",
        )
    # Or the only administrator could leave nobody able to administer
    if db_user == current_user and (
        user_in.is_active is False or user_in.role not in (None, Role.administrator)
    ):
        raise Refused(
            RefusalCode.not_allowed,
            "Administrators cannot switch off or demote their own account",
        )
    role = user_in.role or db_user.role
    level = crud.approval_level_after(db_user, user_in)
    if (role == Role.approver) != (level is not None):
        raise HTTPException(
            status_code=422,
            detail="An approver, and nobody else, has an approval level",
        )
    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )

    db_user = crud.update_user(session=session, db_user=db_user, user_in=user_in)
    return db_user


@router.delete("/{user_id}")
def delete_user(
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
) -> Message:
    """
    Delete a user who has no history.
    """
    # The lock of a decision (app.decisions.approve), so that none is saved while
    # this runs. It comes before the lock of the administrators: in the other
    # order, a delete and a decision could wait for each other for ever.
    session.connection().execute(text("SELECT pg_advisory_xact_lock(1)"))
    _lock_administrators(session, request, current_user)
    user = session.get(User, user_id, with_for_update=True, populate_existing=True)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user == current_user:
        raise Refused(
            RefusalCode.not_allowed, "Super users are not allowed to delete themselves"
        )
    # The record of changes holds the id as text, with no foreign key
    record = manager.transaction_cls
    written = select(func.count()).select_from(record)
    if session.exec(written.where(record.actor_id == str(user.id))).one():
        raise _has_history()
    session.delete(user)
    try:
        session.commit()
    except IntegrityError:  # a row of another table names the person
        session.rollback()
        raise _has_history()
    return Message(message="User deleted successfully")
