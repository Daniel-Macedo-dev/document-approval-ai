"""
The record of changes. Triggers of PostgreSQL-Audit write it inside the database.
This module only declares the models of its two tables, so that the check of the
migrations knows them.
"""

from postgresql_audit.base import versioning_manager  # type: ignore[import-untyped]
from sqlalchemy.orm import DeclarativeBase, configure_mappers
from sqlmodel import SQLModel


class _Base(DeclarativeBase):
    metadata = SQLModel.metadata


versioning_manager.init(_Base)
configure_mappers()  # the library adds transaction.actor_id only now
