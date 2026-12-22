import atexit
from contextlib import contextmanager
from typing import Iterator

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        settings = get_settings()
        pool = ConnectionPool(
            conninfo=settings.DATABASE_URL,
            min_size=settings.DB_POOL_MIN_SIZE,
            max_size=settings.DB_POOL_MAX_SIZE,
            kwargs={"row_factory": dict_row},
            open=False,
        )
        pool.open(wait=True, timeout=15)
        _pool = pool
    return _pool


@contextmanager
def get_connection() -> Iterator[Connection]:
    with get_pool().connection() as connection:
        yield connection


def check_database_connection() -> None:
    with get_connection() as connection:
        connection.execute("SELECT 1").fetchone()


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


atexit.register(close_pool)
