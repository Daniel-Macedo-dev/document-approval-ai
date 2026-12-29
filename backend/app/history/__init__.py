"""
The record of changes. Triggers of PostgreSQL-Audit write it inside the database;
the application only says who is writing. This module also declares the models of
its two tables, so that the check of the migrations knows them.
"""

from contextvars import ContextVar
from typing import Any

from postgresql_audit.base import VersioningManager  # type: ignore[import-untyped]
from sqlalchemy import event
from sqlalchemy.orm import DeclarativeBase, ORMExecuteState, Session, configure_mappers
from sqlmodel import SQLModel

# A user id, or "platform" when no person is behind the write
actor: ContextVar[str] = ContextVar("actor", default="platform")


class _Manager(VersioningManager):  # type: ignore[misc]
    def get_transaction_values(self) -> dict[str, str]:
        return {"actor_id": actor.get()}

    def receive_before_flush(
        self, session: Session, flush_context: Any, instances: Any
    ) -> None:
        # The library looks for models marked __versioned__. The triggers watch
        # tables, so every write needs its author
        self.set_activity_values(session)


class _Base(DeclarativeBase):
    metadata = SQLModel.metadata


manager = _Manager()
manager.init(_Base)
configure_mappers()  # the library adds transaction.actor_id only now


@event.listens_for(Session, "do_orm_execute")
def _record_bulk_write(state: ORMExecuteState) -> None:
    """A write that goes around the flush, such as session.execute(update(...))."""
    if state.is_insert or state.is_update or state.is_delete:
        table = getattr(state.statement, "table", None)
        if getattr(table, "name", None) != "transaction":  # the library's own insert
            manager.set_activity_values(state.session)
