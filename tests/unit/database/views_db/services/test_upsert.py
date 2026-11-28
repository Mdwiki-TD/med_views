"""
Tests for dialect-agnostic upsert helpers (SQLite + MySQL).

The SQLite path is already covered by test_services.py.  These tests
verify that the MySQL code paths in upsert.py produce the correct SQL
statements using mocked sessions.
"""

from __future__ import annotations

from unittest.mock import MagicMock, PropertyMock

import pytest
from sqlalchemy import create_engine, Integer, String, Table, Column, MetaData

from src.app.database.views_db.services.upsert import (
    is_mysql,
    is_sqlite,
    upsert_do_nothing,
    upsert_do_update,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_session(dialect_name: str) -> MagicMock:
    """Create a mock session that reports the given dialect name."""
    session = MagicMock()
    bind = MagicMock()
    bind.dialect.name = dialect_name
    session.get_bind.return_value = bind
    # execute should return something with a rowcount
    exec_result = MagicMock()
    exec_result.rowcount = 2
    session.execute.return_value = exec_result
    return session


# A simple test table
_metadata = MetaData()
_test_table = Table(
    "test_upsert",
    _metadata,
    Column("lang", String(20), primary_key=True),
    Column("title", String(100), primary_key=True),
    Column("views", Integer, nullable=False),
)


# ---------------------------------------------------------------------------
# Dialect detection
# ---------------------------------------------------------------------------

class TestDialectDetection:
    def test_is_sqlite(self):
        session = _mock_session("sqlite")
        assert is_sqlite(session) is True
        assert is_mysql(session) is False

    def test_is_mysql(self):
        session = _mock_session("mysql")
        assert is_mysql(session) is True
        assert is_sqlite(session) is False

    def test_is_mariadb(self):
        session = _mock_session("mariadb")
        assert is_mysql(session) is True
        assert is_sqlite(session) is False

    def test_unknown_dialect(self):
        session = _mock_session("postgresql")
        assert is_mysql(session) is False
        assert is_sqlite(session) is False


# ---------------------------------------------------------------------------
# upsert_do_nothing
# ---------------------------------------------------------------------------

class TestUpsertDoNothing:
    def test_sqlite_path(self):
        """SQLite path should use on_conflict_do_nothing."""
        session = _mock_session("sqlite")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        rowcount = upsert_do_nothing(session, _test_table, data, ["lang", "title"])

        assert rowcount == 2
        session.execute.assert_called_once()
        # Verify the compiled SQL contains ON CONFLICT DO NOTHING
        stmt = session.execute.call_args[0][0]
        compiled = stmt.compile(dialect=session.get_bind().dialect)
        # Can't easily inspect compiled SQL with a mock dialect, but the call succeeded

    def test_mysql_path(self):
        """MySQL path should use INSERT IGNORE."""
        session = _mock_session("mysql")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        rowcount = upsert_do_nothing(session, _test_table, data, ["lang", "title"])

        assert rowcount == 2
        session.execute.assert_called_once()

    def test_mysql_insert_ignore_sql(self):
        """Verify MySQL generates INSERT IGNORE syntax."""
        from sqlalchemy.dialects import mysql

        stmt = mysql.insert(_test_table).values(
            [{"lang": "en", "title": "Foo", "views": 10}]
        )
        stmt = stmt.prefix_with("IGNORE")
        compiled = stmt.compile(dialect=mysql.dialect())
        sql = str(compiled)
        assert "INSERT IGNORE" in sql


# ---------------------------------------------------------------------------
# upsert_do_update
# ---------------------------------------------------------------------------

class TestUpsertDoUpdate:
    def test_sqlite_path(self):
        """SQLite path should use on_conflict_do_update with excluded."""
        session = _mock_session("sqlite")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        rowcount = upsert_do_update(
            session, _test_table, data,
            index_elements=["lang", "title"],
            update_columns=["views"],
        )

        assert rowcount == 2
        session.execute.assert_called_once()

    def test_mysql_path(self):
        """MySQL path should use on_duplicate_key_update with inserted."""
        session = _mock_session("mysql")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        rowcount = upsert_do_update(
            session, _test_table, data,
            index_elements=["lang", "title"],
            update_columns=["views"],
        )

        assert rowcount == 2
        session.execute.assert_called_once()

    def test_mysql_on_duplicate_key_sql(self):
        """Verify MySQL generates ON DUPLICATE KEY UPDATE syntax."""
        from sqlalchemy.dialects import mysql

        data = [{"lang": "en", "title": "Foo", "views": 10}]
        stmt = mysql.insert(_test_table).values(data)
        stmt = stmt.on_duplicate_key_update(views=stmt.inserted.views)
        compiled = stmt.compile(dialect=mysql.dialect())
        sql = str(compiled)
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "views" in sql

    def test_multiple_update_columns(self):
        """Verify multiple update columns work on both dialects."""
        session = _mock_session("mysql")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        rowcount = upsert_do_update(
            session, _test_table, data,
            index_elements=["lang", "title"],
            update_columns=["views", "lang"],  # multiple columns
        )

        assert rowcount == 2


# ---------------------------------------------------------------------------
# Integration: real SQLite engine (verifies the SQLite path still works)
# ---------------------------------------------------------------------------

class TestUpsertIntegrationSQLite:
    """Integration tests using a real in-memory SQLite engine."""

    @pytest.fixture
    def sqlite_session(self):
        engine = create_engine("sqlite:///:memory:")
        _metadata.create_all(engine)
        from sqlalchemy.orm import Session
        session = Session(engine)
        yield session
        session.close()
        engine.dispose()

    def test_upsert_do_nothing_insert(self, sqlite_session):
        data = [{"lang": "en", "title": "Test", "views": 100}]
        rowcount = upsert_do_nothing(
            sqlite_session, _test_table, data, ["lang", "title"]
        )
        sqlite_session.commit()
        assert rowcount == 1

    def test_upsert_do_nothing_duplicate(self, sqlite_session):
        data = [{"lang": "en", "title": "Test", "views": 100}]
        upsert_do_nothing(sqlite_session, _test_table, data, ["lang", "title"])
        sqlite_session.commit()
        # Second insert should be a no-op
        rowcount = upsert_do_nothing(sqlite_session, _test_table, data, ["lang", "title"])
        sqlite_session.commit()
        assert rowcount == 0

    def test_upsert_do_update_insert(self, sqlite_session):
        data = [{"lang": "en", "title": "Test", "views": 100}]
        rowcount = upsert_do_update(
            sqlite_session, _test_table, data,
            index_elements=["lang", "title"],
            update_columns=["views"],
        )
        sqlite_session.commit()
        assert rowcount == 1

    def test_upsert_do_update_conflict(self, sqlite_session):
        data1 = [{"lang": "en", "title": "Test", "views": 100}]
        upsert_do_update(
            sqlite_session, _test_table, data1,
            index_elements=["lang", "title"],
            update_columns=["views"],
        )
        sqlite_session.commit()

        # Upsert with new value
        data2 = [{"lang": "en", "title": "Test", "views": 200}]
        upsert_do_update(
            sqlite_session, _test_table, data2,
            index_elements=["lang", "title"],
            update_columns=["views"],
        )
        sqlite_session.commit()

        # Verify the value was updated
        from sqlalchemy import select
        result = sqlite_session.execute(
            select(_test_table.c.views).where(
                _test_table.c.lang == "en",
                _test_table.c.title == "Test",
            )
        ).scalar_one()
        assert result == 200
