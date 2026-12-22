"""Integration tests for Phase 4 SQLite foundation and BEGIN IMMEDIATE concurrency.

All databases and WAL files are created strictly inside pytest tmp_path.
Test-only tables use a separate DeclarativeBase so app.db.base.Base retains
only the minimal schema_meta table.
"""

import sqlite3
import threading
import time

import pytest
from sqlalchemy import ForeignKey, Integer, String, event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.errors import DatabaseBusyError
from app.db.base import Base, SchemaMeta
from app.db.session import (
    create_session_factory,
    create_sqlite_engine,
    init_db,
    read_session,
    write_transaction,
)


class _TestBase(DeclarativeBase):
    """Isolated base for concurrency and FK test tables only."""


class _Counter(_TestBase):
    __tablename__ = "test_counter"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[int] = mapped_column(Integer, nullable=False)


class _Parent(_TestBase):
    __tablename__ = "test_parent"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False)


class _Reservation(_TestBase):
    __tablename__ = "test_reservation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("test_parent.id", ondelete="CASCADE"),
        nullable=False,
    )
    label: Mapped[str] = mapped_column(String(32), nullable=False)


def test_engine_creation_does_not_touch_filesystem(tmp_path):
    db_path = tmp_path / "lazy_parent" / "bitesync.db"
    engine = create_sqlite_engine(db_path)
    try:
        assert not db_path.parent.exists()
        assert not db_path.exists()
    finally:
        engine.dispose()


def test_init_db_creates_schema_meta_only_and_sets_pragmas(tmp_path):
    import app.db.models  # noqa: F401

    expected_tables = {
        "schema_meta",
        "campuses",
        "restaurants",
        "menu_items",
        "food_groups",
        "group_members",
        "cart_items",
        "bill_splits",
        "bill_split_lines",
    }
    db_path = tmp_path / "data" / "bitesync.db"
    assert set(Base.metadata.tables.keys()) == expected_tables

    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        assert db_path.exists()

        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            session.add(SchemaMeta(key="phase", value="4"))

        with read_session(session_factory) as session:
            row = session.execute(
                select(SchemaMeta).where(SchemaMeta.key == "phase")
            ).scalar_one()
            assert row.value == "4"
            assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            assert str(session.execute(text("PRAGMA journal_mode")).scalar_one()).casefold() == "wal"
            assert session.execute(text("PRAGMA synchronous")).scalar_one() == 1
            assert session.execute(text("PRAGMA busy_timeout")).scalar_one() == 5000
            table_names = {
                name
                for (name,) in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert table_names == expected_tables
    finally:
        engine.dispose()


def test_begin_immediate_for_writes_and_deferred_begin_for_reads(tmp_path):
    db_path = tmp_path / "trace.db"
    statements: list[str] = []
    engine = create_sqlite_engine(db_path)

    @event.listens_for(engine, "connect")
    def _attach_trace(dbapi_connection, _record):
        dbapi_connection.set_trace_callback(statements.append)

    try:
        init_db(engine)
        statements.clear()

        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            session.execute(select(SchemaMeta)).all()
            session.add(SchemaMeta(key="trace", value="ok"))

        write_tx_statements = [s for s in statements if s.strip()]
        begin_index = next(
            i for i, stmt in enumerate(write_tx_statements) if stmt.upper() == "BEGIN IMMEDIATE"
        )
        first_query_index = next(
            i for i, stmt in enumerate(write_tx_statements) if stmt.upper().startswith("SELECT")
        )
        assert begin_index < first_query_index
        assert any(stmt.upper() == "COMMIT" for stmt in write_tx_statements)

        statements.clear()
        with read_session(session_factory) as session:
            rows = session.execute(select(SchemaMeta)).scalars().all()
            assert {row.key: row.value for row in rows} == {
                "schema_version": "5",
                "trace": "ok",
            }

        read_tx_statements = [s for s in statements if s.strip()]
        assert any(stmt.upper() == "BEGIN" for stmt in read_tx_statements)
        assert not any(stmt.upper() == "BEGIN IMMEDIATE" for stmt in read_tx_statements)
        assert any(stmt.upper() == "ROLLBACK" for stmt in read_tx_statements)
    finally:
        engine.dispose()


def test_eight_thread_counter_serializes_to_exact_eight(tmp_path):
    db_path = tmp_path / "counter.db"
    engine = create_sqlite_engine(db_path, timeout_seconds=10.0, busy_timeout_ms=10000)
    try:
        init_db(engine)
        _TestBase.metadata.create_all(bind=engine)
        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            session.add(_Counter(id=1, value=0))

        barrier = threading.Barrier(8)
        errors: list[BaseException] = []
        errors_lock = threading.Lock()

        def worker() -> None:
            try:
                barrier.wait(timeout=5)
                with write_transaction(session_factory) as session:
                    counter = session.execute(
                        select(_Counter).where(_Counter.id == 1)
                    ).scalar_one()
                    current = counter.value
                    time.sleep(0.015)
                    counter.value = current + 1
            except BaseException as exc:  # pragma: no cover - asserted empty below
                with errors_lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            assert not thread.is_alive()

        assert errors == []
        with read_session(session_factory) as session:
            final_value = session.execute(
                select(_Counter.value).where(_Counter.id == 1)
            ).scalar_one()
            assert final_value == 8
    finally:
        engine.dispose()


def test_ten_thread_capacity_allows_exactly_five_reservations(tmp_path):
    db_path = tmp_path / "capacity.db"
    engine = create_sqlite_engine(db_path, timeout_seconds=10.0, busy_timeout_ms=10000)
    try:
        init_db(engine)
        _TestBase.metadata.create_all(bind=engine)
        session_factory = create_session_factory(engine)
        with write_transaction(session_factory) as session:
            session.add(_Parent(id=1, name="group-cap"))

        barrier = threading.Barrier(10)
        outcomes: list[bool] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(index: int) -> None:
            try:
                barrier.wait(timeout=5)
                with write_transaction(session_factory) as session:
                    count = session.execute(
                        select(func.count(_Reservation.id)).where(_Reservation.parent_id == 1)
                    ).scalar_one()
                    time.sleep(0.015)
                    if count < 5:
                        session.add(_Reservation(parent_id=1, label=f"slot-{index}"))
                        reserved = True
                    else:
                        reserved = False
                with lock:
                    outcomes.append(reserved)
            except BaseException as exc:  # pragma: no cover - asserted empty below
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            assert not thread.is_alive()

        assert errors == []
        assert sum(outcomes) == 5
        assert len(outcomes) == 10
        with read_session(session_factory) as session:
            total = session.execute(select(func.count(_Reservation.id))).scalar_one()
            assert total == 5
    finally:
        engine.dispose()


def test_write_transaction_rolls_back_atomically_on_error(tmp_path):
    db_path = tmp_path / "rollback.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        session_factory = create_session_factory(engine)

        with pytest.raises(RuntimeError, match="boom"):
            with write_transaction(session_factory) as session:
                session.add(SchemaMeta(key="partial", value="should-not-persist"))
                session.flush()
                raise RuntimeError("boom")

        with read_session(session_factory) as session:
            row = session.execute(
                select(SchemaMeta).where(SchemaMeta.key == "partial")
            ).scalar_one_or_none()
            assert row is None
    finally:
        engine.dispose()


def test_foreign_keys_are_enforced(tmp_path):
    db_path = tmp_path / "fk.db"
    engine = create_sqlite_engine(db_path)
    try:
        init_db(engine)
        _TestBase.metadata.create_all(bind=engine)
        session_factory = create_session_factory(engine)

        with pytest.raises(IntegrityError):
            with write_transaction(session_factory) as session:
                session.add(_Reservation(parent_id=999, label="orphan"))
                session.flush()
    finally:
        engine.dispose()


def test_sqlite_busy_maps_to_sanitized_database_busy_error(tmp_path):
    db_path = tmp_path / "sentinel_locked_secret.db"
    engine = create_sqlite_engine(db_path, timeout_seconds=0.1, busy_timeout_ms=100)
    raw_conn = None
    try:
        init_db(engine)
        raw_conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=1.0)
        raw_conn.execute("BEGIN IMMEDIATE")

        session_factory = create_session_factory(engine)
        with pytest.raises(DatabaseBusyError) as exc_info:
            with write_transaction(session_factory) as session:
                session.add(SchemaMeta(key="blocked", value="yes"))

        err = exc_info.value
        assert err.status_code == 503
        assert err.code == "DATABASE_BUSY"
        assert err.message == "Database is temporarily busy."
        assert "sentinel_locked_secret" not in err.message
        assert "sqlite" not in err.message.casefold()
        assert "locked" not in err.message.casefold()
    finally:
        if raw_conn is not None:
            raw_conn.execute("ROLLBACK")
            raw_conn.close()
        engine.dispose()
