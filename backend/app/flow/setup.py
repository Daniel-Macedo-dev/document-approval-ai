"""The tables of the libraries, made after the migrations at every start."""

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from procrastinate import App, SyncPsycopgConnector

from app.core.config import settings


def set_up() -> None:
    with psycopg.connect(settings.LIBPQ_URL) as database:
        query = "SELECT to_regclass('procrastinate_jobs') IS NULL"
        missing = database.execute(query).fetchone() == (True,)
    if missing:  # the schema of Procrastinate can be applied only once
        queue = App(connector=SyncPsycopgConnector(conninfo=settings.LIBPQ_URL))
        with queue.open():
            queue.schema_manager.apply_schema()
    with PostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
        saver.setup()


if __name__ == "__main__":
    set_up()
