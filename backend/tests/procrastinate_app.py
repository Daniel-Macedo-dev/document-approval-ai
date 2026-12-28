"""The smallest Procrastinate app, to create its tables in a scratch database."""

import os

from procrastinate import App, PsycopgConnector

app = App(
    connector=PsycopgConnector(
        conninfo=os.environ["DATABASE_URL"].replace("+psycopg", "")
    )
)
