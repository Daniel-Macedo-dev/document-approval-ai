import logging

from sqlmodel import Session, create_engine, select

from app import (
    crud,
    history,  # noqa: F401  (every session then records its author)
)
from app.core.config import settings
from app.models import User, UserCreate
from app.statuses import Role

logger = logging.getLogger(__name__)
PLACES = 10  # requests of one API process that may hold a session at the same moment
SPARE = 5  # connections beyond those, for a session that gave its place back early
engine = create_engine(
    str(settings.DATABASE_URL),
    pool_pre_ping=True,
    pool_size=PLACES,
    max_overflow=SPARE,
)


# make sure all SQLModel models are imported (app.models) before initializing DB
# otherwise, SQLModel might fail to initialize relationships properly
# for more details: https://github.com/fastapi/full-stack-fastapi-template/issues/28


def init_db(session: Session) -> None:
    # Tables should be created with Alembic migrations
    # But if you don't want to use migrations, create
    # the tables un-commenting the next lines
    # from sqlmodel import SQLModel

    # This works because the models are already imported and registered from app.models
    # SQLModel.metadata.create_all(engine)

    # This runs at every start, so it only acts while there is no administrator
    if session.exec(select(User).where(User.role == Role.administrator)).first():
        return
    if crud.get_user_by_email(session=session, email=settings.FIRST_SUPERUSER):
        logger.warning(
            "No administrator was created: there is none, but the FIRST_SUPERUSER "
            "e-mail belongs to an ordinary user. That account was not changed."
        )
        return
    user_in = UserCreate(
        email=settings.FIRST_SUPERUSER,
        password=settings.FIRST_SUPERUSER_PASSWORD,
        role=Role.administrator,
    )
    crud.create_user(session=session, user_create=user_in)
