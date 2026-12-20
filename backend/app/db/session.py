"""SQLite engine, PRAGMA hooks, and BEGIN IMMEDIATE transaction helpers.

Importing this module or constructing an engine does not create any database
file or parent directory. Directory and schema creation happen only when
init_db() is called explicitly (application lifespan startup or test setup).
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, event, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import DatabaseBusyError
from app.db.base import Base, SchemaMeta

DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_BUSY_TIMEOUT_MS = 5000
SCHEMA_VERSION_KEY = "schema_version"
EXPECTED_SCHEMA_VERSION = "5"
COMPATIBLE_LEGACY_VERSIONS = frozenset({"4"})


class SchemaVersionError(RuntimeError):
    """Raised when an existing database has an unsupported schema version."""


def _is_sqlite_busy_error(exc: BaseException) -> bool:
    orig = exc.orig if isinstance(exc, SQLAlchemyOperationalError) else exc
    if not isinstance(orig, sqlite3.OperationalError):
        return False
    text = str(orig).casefold()
    return "locked" in text or "busy" in text


def create_sqlite_engine(
    database_path: Path,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> Engine:
    """Create a file-backed SQLite engine without touching the filesystem."""
    if not isinstance(database_path, Path):
        raise ValueError("database_path must be a pathlib.Path instance.")
    raw = str(database_path)
    if not raw or raw.casefold() == ":memory:" or raw.casefold().startswith("file:"):
        raise ValueError("File-backed SQLite path is required.")
    if timeout_seconds <= 0 or busy_timeout_ms < 0:
        raise ValueError("Timeouts must be non-negative (timeout_seconds > 0).")

    url = URL.create(drivername="sqlite", database=raw)
    engine = create_engine(
        url,
        future=True,
        connect_args={
            "timeout": timeout_seconds,
            "check_same_thread": False,
        },
    )
    busy_ms = int(busy_timeout_ms)

    @event.listens_for(engine, "connect")
    def _configure_sqlite_connection(dbapi_connection: sqlite3.Connection, _record: object) -> None:
        # Disable Python sqlite3's implicit deferred BEGIN so SQLAlchemy owns boundaries.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"PRAGMA busy_timeout = {busy_ms}")
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn: Connection) -> None:
        if conn.info.get("begin_immediate", False):
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.exec_driver_sql("BEGIN")

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy 2.x sessionmaker bound to engine."""
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db(engine: Engine) -> None:
    """Explicitly create parent directory, register Phase 5A schema, and track version."""
    database = engine.url.database
    if not database or database.casefold() == ":memory:":
        raise ValueError("File-backed SQLite engine is required for init_db().")
    Path(database).parent.mkdir(parents=True, exist_ok=True)

    # Register Stage 5A ORM models lazily so importing app.db stays lightweight.
    import app.db.models  # noqa: F401

    try:
        with engine.connect() as conn:
            has_meta = conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type='table' AND name='schema_meta'"
                )
            ).scalar_one_or_none()
            if has_meta is not None:
                existing_version = conn.execute(
                    text("SELECT value FROM schema_meta WHERE key = :key"),
                    {"key": SCHEMA_VERSION_KEY},
                ).scalar_one_or_none()
                if (
                    existing_version is not None
                    and existing_version != EXPECTED_SCHEMA_VERSION
                    and existing_version not in COMPATIBLE_LEGACY_VERSIONS
                ):
                    raise SchemaVersionError(
                        "Unsupported database schema version; "
                        f"expected {EXPECTED_SCHEMA_VERSION}."
                    )

        Base.metadata.create_all(bind=engine)

        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            meta_row = session.execute(
                select(SchemaMeta).where(SchemaMeta.key == SCHEMA_VERSION_KEY)
            ).scalar_one_or_none()
            if meta_row is None:
                session.add(
                    SchemaMeta(key=SCHEMA_VERSION_KEY, value=EXPECTED_SCHEMA_VERSION)
                )
            elif meta_row.value in COMPATIBLE_LEGACY_VERSIONS:
                meta_row.value = EXPECTED_SCHEMA_VERSION
    except (SQLAlchemyOperationalError, sqlite3.OperationalError) as exc:
        if _is_sqlite_busy_error(exc):
            raise DatabaseBusyError() from None
        raise


def _resolve_engine(session_factory: sessionmaker[Session]) -> Engine:
    bind = session_factory.kw.get("bind")
    if not isinstance(bind, Engine):
        raise ValueError("session_factory must be bound to an Engine.")
    return bind


@contextmanager
def write_transaction(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Yield a Session running inside a serialized BEGIN IMMEDIATE transaction."""
    engine = _resolve_engine(session_factory)
    try:
        with engine.connect() as conn:
            conn.info["begin_immediate"] = True
            session = session_factory(bind=conn)
            try:
                with session.begin():
                    yield session
            finally:
                session.close()
                conn.info.pop("begin_immediate", None)
    except (SQLAlchemyOperationalError, sqlite3.OperationalError) as exc:
        if _is_sqlite_busy_error(exc):
            raise DatabaseBusyError() from None
        raise


@contextmanager
def read_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Yield a read-only Session running inside a deferred BEGIN transaction."""
    engine = _resolve_engine(session_factory)
    try:
        with engine.connect() as conn:
            conn.info["begin_immediate"] = False
            session = session_factory(bind=conn)
            try:
                with session.begin():
                    yield session
                    session.rollback()
            finally:
                session.close()
                conn.info.pop("begin_immediate", None)
    except (SQLAlchemyOperationalError, sqlite3.OperationalError) as exc:
        if _is_sqlite_busy_error(exc):
            raise DatabaseBusyError() from None
        raise
