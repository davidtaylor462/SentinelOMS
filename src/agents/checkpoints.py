"""Postgres storage for graph checkpoints, so incidents outlive the API's disk."""

import time

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_OPTIONS = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}


def postgres_checkpointer(url: str, *, attempts: int = 15, delay: float = 2,
                          timeout: int = 5) -> PostgresSaver:
    """Waits for the database a bounded time. Never falls back to local storage."""
    for attempt in range(1, attempts + 1):
        try:
            with Connection.connect(url, connect_timeout=timeout, **_OPTIONS):
                break
        except Exception as error:  # type name only: the URL holds a password
            if attempt == attempts:
                raise RuntimeError(f"Could not connect to the database after {attempts} attempts: "
                                   f"{type(error).__name__}.") from None
            time.sleep(delay)
    # A checked pool replaces connections the database dropped.
    pool = ConnectionPool(url, min_size=1, max_size=4, open=True, kwargs=_OPTIONS,
                          check=ConnectionPool.check_connection)
    saver = PostgresSaver(pool)
    saver.setup()
    return saver
