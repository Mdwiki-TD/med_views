"""
Tests for the dialect-aware bulk upsert methods of CRUDService (SQLite + MySQL).

The MySQL paths are verified with a mocked session by compiling the statement
that CRUDService hands to ``session.execute``. The SQLite paths are verified
against a real in-memory engine.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import Integer, String, create_engine
from sqlalchemy.dialects import mysql, sqlite
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from src.app.database.views_db.services.crud_service import CRUDService

# ---------------------------------------------------------------------------
# Test model and service
# ---------------------------------------------------------------------------


class Base(DeclarativeBase):
    pass


class UpsertRow(Base):
    __tablename__ = "test_upsert"

    lang: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(100), primary_key=True)
    views: Mapped[int] = mapped_column(Integer, nullable=False)


class UpsertService(CRUDService[UpsertRow]):
    model = UpsertRow


KEYS = ["lang", "title"]
DATA = [{"lang": "en", "title": "Foo", "views": 10}]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_session(dialect_name: str) -> MagicMock:
    """Create a mock session that reports the given dialect name."""
    session = MagicMock()
    session.get_bind.return_value.dialect.name = dialect_name
    session.execute.return_value.rowcount = 2
    return session


def _executed_sql(session: MagicMock, dialect) -> str:
    """Compile the statement passed to session.execute with a real dialect."""
    session.execute.assert_called_once()
    stmt = session.execute.call_args[0][0]
    return str(stmt.compile(dialect=dialect))


# ---------------------------------------------------------------------------
# Dialect detection
# ---------------------------------------------------------------------------


class TestDialectDetection:
    @pytest.mark.parametrize(
        ("name", "is_sqlite", "is_mysql"),
        [
            ("sqlite", True, False),
            ("mysql", False, True),
            ("mariadb", False, True),
            ("postgresql", False, False),
        ],
    )
    def test_detection(self, name, is_sqlite, is_mysql):
        service = UpsertService(_mock_session(name))
        assert service._is_sqlite() is is_sqlite
        assert service._is_mysql() is is_mysql
        assert service.dialect_name == name


# ---------------------------------------------------------------------------
# bulk_upsert_do_nothing
# ---------------------------------------------------------------------------


class TestBulkUpsertDoNothing:
    def test_empty_data_is_noop(self):
        session = _mock_session("mysql")
        assert UpsertService(session).bulk_upsert_do_nothing([], KEYS) == 0
        session.execute.assert_not_called()

    def test_sqlite_sql(self):
        session = _mock_session("sqlite")

        rowcount = UpsertService(session).bulk_upsert_do_nothing(DATA, KEYS)

        assert rowcount == 2
        sql = _executed_sql(session, sqlite.dialect())
        assert "ON CONFLICT (lang, title) DO NOTHING" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_mysql_sql(self, name):
        session = _mock_session(name)

        rowcount = UpsertService(session).bulk_upsert_do_nothing(DATA, KEYS)

        assert rowcount == 2
        sql = _executed_sql(session, mysql.dialect())
        assert "INSERT IGNORE" in sql


# ---------------------------------------------------------------------------
# bulk_upsert_do_update
# ---------------------------------------------------------------------------


class TestBulkUpsertDoUpdate:
    def test_empty_data_is_noop(self):
        session = _mock_session("sqlite")
        assert UpsertService(session).bulk_upsert_do_update([], KEYS, ["views"]) == 0
        session.execute.assert_not_called()

    def test_sqlite_sql(self):
        session = _mock_session("sqlite")

        rowcount = UpsertService(session).bulk_upsert_do_update(DATA, KEYS, ["views"])

        assert rowcount == 2
        sql = _executed_sql(session, sqlite.dialect())
        assert "ON CONFLICT (lang, title) DO UPDATE SET views = excluded.views" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_mysql_sql(self, name):
        session = _mock_session(name)

        rowcount = UpsertService(session).bulk_upsert_do_update(DATA, KEYS, ["views"])

        assert rowcount == 2
        sql = _executed_sql(session, mysql.dialect())
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "views" in sql.split("ON DUPLICATE KEY UPDATE")[1]

    def test_multiple_update_columns_mysql(self):
        session = _mock_session("mysql")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        UpsertService(session).bulk_upsert_do_update(data, KEYS, ["views", "title"])

        update_clause = _executed_sql(session, mysql.dialect()).split("ON DUPLICATE KEY UPDATE")[1]
        assert "views" in update_clause
        assert "title" in update_clause


# ---------------------------------------------------------------------------
# Integration: real SQLite engine
# ---------------------------------------------------------------------------


class TestBulkUpsertIntegrationSQLite:
    @pytest.fixture
    def service(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = Session(engine)
        yield UpsertService(session)
        session.close()
        engine.dispose()

    def test_do_nothing_insert(self, service):
        rowcount = service.bulk_upsert_do_nothing([{"lang": "en", "title": "Test", "views": 100}], KEYS)
        service.commit_or_rollback()

        assert rowcount == 1
        assert service.count() == 1

    def test_do_nothing_duplicate_keeps_original(self, service):
        service.bulk_upsert_do_nothing([{"lang": "en", "title": "Test", "views": 100}], KEYS)
        service.commit_or_rollback()

        rowcount = service.bulk_upsert_do_nothing([{"lang": "en", "title": "Test", "views": 999}], KEYS)
        service.commit_or_rollback()
        service.expire_all()

        assert rowcount == 0
        assert service.get_by(lang="en", title="Test").views == 100

    def test_do_update_insert(self, service):
        rowcount = service.bulk_upsert_do_update([{"lang": "en", "title": "Test", "views": 100}], KEYS, ["views"])
        service.commit_or_rollback()

        assert rowcount == 1
        assert service.count() == 1

    def test_do_update_conflict_updates_value(self, service):
        service.bulk_upsert_do_update([{"lang": "en", "title": "Test", "views": 100}], KEYS, ["views"])
        service.commit_or_rollback()

        service.bulk_upsert_do_update([{"lang": "en", "title": "Test", "views": 200}], KEYS, ["views"])
        service.commit_or_rollback()
        service.expire_all()

        assert service.count() == 1
        assert service.get_by(lang="en", title="Test").views == 200
