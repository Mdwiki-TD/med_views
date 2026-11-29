"""
Tests for the dialect-aware bulk upsert methods of CRUDService (SQLite + MySQL).

The MySQL paths are verified with a mocked session by compiling the statement
that CRUDService hands to ``session.execute``. The SQLite paths are verified
against a real in-memory engine.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import Integer, String, create_engine, select
from sqlalchemy.dialects import mysql, sqlite
from sqlalchemy.orm import Mapped, Session, mapped_column

from src.app.database.views_db.models import BaseModel, Statistic, Title, View
from src.app.database.views_db.services.crud_service import CRUDService

# ---------------------------------------------------------------------------
# Test model and service
# ---------------------------------------------------------------------------


def load_crud(session, _model: type):

    class TestCRUD(CRUDService[_model]):
        model = _model

        def __init__(self, session: Session) -> None:
            super().__init__(session)

    return TestCRUD(session)


class UpsertRow(BaseModel):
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


class TestBulkUpsertDoNothingExtended:
    def test_empty_data_is_noop(self):
        session = _mock_session("mysql")
        assert (
            UpsertService(session).bulk_upsert_do_nothing(
                items=[],
                index_elements=KEYS,
            )
            == 0
        )
        session.execute.assert_not_called()

    def test_sqlite_sql(self):
        session = _mock_session("sqlite")

        rowcount = UpsertService(session).bulk_upsert_do_nothing(
            items=DATA,
            index_elements=KEYS,
        )

        assert rowcount == 2
        sql = _executed_sql(session, sqlite.dialect())
        assert "ON CONFLICT (lang, title) DO NOTHING" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_mysql_sql(self, name):
        session = _mock_session(name)

        rowcount = UpsertService(session).bulk_upsert_do_nothing(
            items=DATA,
            index_elements=KEYS,
        )

        assert rowcount == 2
        sql = _executed_sql(session, mysql.dialect())
        assert "INSERT IGNORE" in sql


# ---------------------------------------------------------------------------
# bulk_upsert_do_update
# ---------------------------------------------------------------------------


class TestBulkUpsertDoUpdateExtended:
    def test_empty_data_is_noop(self):
        session = _mock_session("sqlite")

        rowcount = UpsertService(session).bulk_upsert_do_update(
            items=[],
            index_elements=KEYS,
            update_columns=["views"],
        )

        assert rowcount == 0
        session.execute.assert_not_called()

    def test_sqlite_sql(self):
        session = _mock_session("sqlite")

        rowcount = UpsertService(session).bulk_upsert_do_update(
            items=DATA,
            index_elements=KEYS,
            update_columns=["views"],
        )

        assert rowcount == 2
        sql = _executed_sql(session, sqlite.dialect())
        assert "ON CONFLICT (lang, title) DO UPDATE SET views = excluded.views" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_mysql_sql(self, name):
        session = _mock_session(name)

        rowcount = UpsertService(session).bulk_upsert_do_update(
            items=DATA,
            index_elements=KEYS,
            update_columns=["views"],
        )

        assert rowcount == 2
        sql = _executed_sql(session, mysql.dialect())
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "views" in sql.split("ON DUPLICATE KEY UPDATE")[1]

    def test_multiple_update_columns_mysql(self):
        session = _mock_session("mysql")
        data = [{"lang": "en", "title": "Foo", "views": 10}]

        UpsertService(session).bulk_upsert_do_update(
            items=data,
            index_elements=KEYS,
            update_columns=["views", "title"],
        )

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
        BaseModel.metadata.create_all(engine)
        session = Session(engine)
        yield UpsertService(session)
        session.close()
        engine.dispose()

    def test_do_nothing_insert(self, service):
        rowcount = service.bulk_upsert_do_nothing(
            items=[{"lang": "en", "title": "Test", "views": 100}],
            index_elements=KEYS,
        )
        service.commit_or_rollback()

        assert rowcount == 1
        assert service.count() == 1

    def test_do_nothing_duplicate_keeps_original(self, service):
        service.bulk_upsert_do_nothing(
            items=[{"lang": "en", "title": "Test", "views": 100}],
            index_elements=KEYS,
        )
        service.commit_or_rollback()

        rowcount = service.bulk_upsert_do_nothing(
            items=[{"lang": "en", "title": "Test", "views": 999}],
            index_elements=KEYS,
        )
        service.commit_or_rollback()
        service.expire_all()

        assert rowcount == 0
        assert service.get_by(lang="en", title="Test").views == 100

    def test_do_update_insert(self, service):
        rowcount = service.bulk_upsert_do_update(
            items=[{"lang": "en", "title": "Test", "views": 100}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        service.commit_or_rollback()

        assert rowcount == 1
        assert service.count() == 1

    def test_do_update_conflict_updates_value(self, service):
        service.bulk_upsert_do_update(
            items=[{"lang": "en", "title": "Test", "views": 100}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        service.commit_or_rollback()

        service.bulk_upsert_do_update(
            items=[{"lang": "en", "title": "Test", "views": 200}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        service.commit_or_rollback()
        service.expire_all()

        assert service.count() == 1
        assert service.get_by(lang="en", title="Test").views == 200


# ---------------------------------------------------------------------------
# bulk_upsert_do_nothing
# ---------------------------------------------------------------------------


class TestBulkUpsertDoNothing:
    def test_insert(self, session):
        crud = load_crud(session, _model=Title)
        data = [
            {"lang": "en", "title": "A"},
            {"lang": "en", "title": "B"},
        ]
        rowcount = crud.bulk_upsert_do_nothing(
            items=data,
            index_elements=["lang", "title"],
        )
        session.commit()
        assert rowcount == 2
        assert crud.count() == 2

    def test_duplicate_ignored(self, session):
        crud = load_crud(session, _model=Title)
        data = [{"lang": "en", "title": "A"}]
        crud.bulk_upsert_do_nothing(
            items=data,
            index_elements=["lang", "title"],
        )
        session.commit()
        # Second insert of same data should be a no-op
        rowcount = crud.bulk_upsert_do_nothing(
            items=data,
            index_elements=["lang", "title"],
        )
        session.commit()
        assert rowcount == 0
        assert crud.count() == 1

    def test_empty_data(self, session):
        crud = load_crud(session, _model=Title)
        rowcount = crud.bulk_upsert_do_nothing(
            items=[],
            index_elements=["lang", "title"],
        )
        assert rowcount == 0


# ---------------------------------------------------------------------------
# bulk_upsert_do_update
# ---------------------------------------------------------------------------


class TestBulkUpsertDoUpdate:
    def test_insert(self, session):
        crud = load_crud(session, _model=View)
        data = [
            {"lang": "en", "title": "A", "year": 2024, "agent_type": "all_agents", "views": 100},
            {"lang": "en", "title": "B", "year": 2024, "agent_type": "all_agents", "views": 200},
        ]
        rowcount = crud.bulk_upsert_do_update(
            data,
            index_elements=["lang", "title", "year", "agent_type"],
            update_columns=["views"],
        )
        session.commit()
        assert rowcount == 2

    def test_conflict_updates(self, session):
        crud = load_crud(session, _model=View)
        data1 = [{"lang": "en", "title": "A", "year": 2024, "agent_type": "all_agents", "views": 100}]
        crud.bulk_upsert_do_update(
            data1,
            index_elements=["lang", "title", "year", "agent_type"],
            update_columns=["views"],
        )
        session.commit()

        # Upsert with new views value
        data2 = [{"lang": "en", "title": "A", "year": 2024, "agent_type": "all_agents", "views": 999}]
        crud.bulk_upsert_do_update(
            data2,
            index_elements=["lang", "title", "year", "agent_type"],
            update_columns=["views"],
        )
        session.commit()

        # Verify updated
        result = session.execute(
            select(View.views).where(
                View.lang == "en",
                View.title == "A",
                View.year == 2024,
            )
        ).scalar_one()
        assert result == 999

    def test_multiple_update_columns(self, session):

        crud = load_crud(session, _model=Statistic)

        data1 = [
            {
                "lang": "en",
                "year": 2024,
                "articles": 10,
                "empty_views": 2,
                "not_empty_views": 8,
                "hash_count": 1,
                "total_views": 100,
            }
        ]
        crud.bulk_upsert_do_update(
            data1,
            index_elements=["lang", "year"],
            update_columns=["articles", "empty_views", "not_empty_views", "hash_count", "total_views"],
        )
        session.commit()

        # Update with new values
        data2 = [
            {
                "lang": "en",
                "year": 2024,
                "articles": 20,
                "empty_views": 4,
                "not_empty_views": 16,
                "hash_count": 2,
                "total_views": 200,
            }
        ]
        crud.bulk_upsert_do_update(
            data2,
            index_elements=["lang", "year"],
            update_columns=["articles", "empty_views", "not_empty_views", "hash_count", "total_views"],
        )
        session.commit()

        stat = session.execute(select(Statistic).where(Statistic.lang == "en", Statistic.year == 2024)).scalar_one()
        assert stat.articles == 20
        assert stat.total_views == 200

    def test_empty_data(self, session):
        crud = load_crud(session, _model=View)
        rowcount = crud.bulk_upsert_do_update(
            items=[],
            index_elements=["lang", "title", "year", "agent_type"],
            update_columns=["views"],
        )
        assert rowcount == 0
