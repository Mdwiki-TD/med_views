"""
Tests for CRUDService — generic CRUD operations including dialect-agnostic
bulk upsert and delete_by.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.app.database.views_db.models import LanguageCount, Statistic, Title, View
from src.app.database.views_db.services.crud_service import CRUDService


@pytest.fixture
def engine():
    """Create an in-memory SQLite engine with all tables."""
    eng = create_engine("sqlite:///:memory:")
    from src.app.database.views_db.models import BaseModel

    BaseModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    """Provide a transactional session."""
    sess = Session(engine)
    yield sess
    sess.close()


def load_crud(session, _model: type):

    class TestCRUD(CRUDService[_model]):
        model = _model

        def __init__(self, session: Session) -> None:
            super().__init__(session)

    return TestCRUD(session)


# ---------------------------------------------------------------------------
# CRUDService construction
# ---------------------------------------------------------------------------


class TestCRUDServiceInit:
    def test_requires_model(self, session):
        """CRUDService without model raises ValueError."""
        with pytest.raises(ValueError, match="requires a model"):
            CRUDService(session)

    def test_explicit_model(self, session):
        """load_crud(session, _model=Title) works."""
        crud = load_crud(session, _model=Title)
        assert crud.model is Title
        assert crud.model_name == "Title"

    def test_subclass_with_class_attr(self, session):
        """Subclass with model class attribute works."""

        class TitleCRUD(CRUDService[Title]):
            model = Title

        crud = TitleCRUD(session)
        assert crud.model is Title


# ---------------------------------------------------------------------------
# count / exists / list / delete_by
# ---------------------------------------------------------------------------


class TestCRUDServiceReads:
    def test_count_empty(self, session):
        crud = load_crud(session, _model=Title)
        assert crud.count() == 0

    def test_count_with_filter(self, session):
        crud = load_crud(session, _model=Title)
        session.add_all(
            [
                Title(lang="en", title="A"),
                Title(lang="en", title="B"),
                Title(lang="fr", title="C"),
            ]
        )
        session.commit()
        assert crud.count(filters={"lang": "en"}) == 2
        assert crud.count(filters={"lang": "fr"}) == 1

    def test_exists(self, session):
        crud = load_crud(session, _model=Title)
        session.add(Title(lang="en", title="A"))
        session.commit()
        assert crud.exists(lang="en", title="A") is True
        assert crud.exists(lang="en", title="Z") is False

    def test_list_with_filter(self, session):
        crud = load_crud(session, _model=Title)
        session.add_all(
            [
                Title(lang="en", title="A"),
                Title(lang="en", title="B"),
                Title(lang="fr", title="C"),
            ]
        )
        session.commit()
        results = crud.list(filters={"lang": "en"})
        assert len(results) == 2

    def test_list_with_limit(self, session):
        crud = load_crud(session, _model=Title)
        session.add_all(
            [
                Title(lang="en", title="A"),
                Title(lang="en", title="B"),
                Title(lang="en", title="C"),
            ]
        )
        session.commit()
        results = crud.list(limit=2)
        assert len(results) == 2

    def test_delete_by(self, session):
        crud = load_crud(session, _model=Title)
        session.add_all(
            [
                Title(lang="en", title="A"),
                Title(lang="en", title="B"),
                Title(lang="fr", title="C"),
            ]
        )
        session.commit()
        deleted = crud.delete_by(lang="en")
        session.commit()
        assert deleted == 2
        assert crud.count() == 1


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
        rowcount = crud.bulk_upsert_do_nothing(data, index_elements=["lang", "title"])
        session.commit()
        assert rowcount == 2
        assert crud.count() == 2

    def test_duplicate_ignored(self, session):
        crud = load_crud(session, _model=Title)
        data = [{"lang": "en", "title": "A"}]
        crud.bulk_upsert_do_nothing(data, index_elements=["lang", "title"])
        session.commit()
        # Second insert of same data should be a no-op
        rowcount = crud.bulk_upsert_do_nothing(data, index_elements=["lang", "title"])
        session.commit()
        assert rowcount == 0
        assert crud.count() == 1

    def test_empty_data(self, session):
        crud = load_crud(session, _model=Title)
        rowcount = crud.bulk_upsert_do_nothing([], index_elements=["lang", "title"])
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
            [],
            index_elements=["lang", "title", "year", "agent_type"],
            update_columns=["views"],
        )
        assert rowcount == 0


# ---------------------------------------------------------------------------
# LanguageCount upsert (3-part composite key)
# ---------------------------------------------------------------------------


class TestLanguageCountUpsert:
    def test_upsert_language_count(self, session):
        crud = load_crud(session, _model=LanguageCount)
        data = [{"lang": "en", "year": 2024, "agent_type": "all_agents", "total_views": 500}]
        crud.bulk_upsert_do_update(
            data,
            index_elements=["lang", "year", "agent_type"],
            update_columns=["total_views"],
        )
        session.commit()

        # Verify insert
        result = session.execute(
            select(LanguageCount.total_views).where(
                LanguageCount.lang == "en",
                LanguageCount.year == 2024,
            )
        ).scalar_one()
        assert result == 500

        # Upsert update
        data2 = [{"lang": "en", "year": 2024, "agent_type": "all_agents", "total_views": 1000}]
        crud.bulk_upsert_do_update(
            data2,
            index_elements=["lang", "year", "agent_type"],
            update_columns=["total_views"],
        )
        session.commit()

        result = session.execute(
            select(LanguageCount.total_views).where(
                LanguageCount.lang == "en",
                LanguageCount.year == 2024,
            )
        ).scalar_one()
        assert result == 1000
