"""
Shared models and fixtures for the crud_service unit tests.

The unit tests are self-contained: they use their own private declarative base
and an in-memory SQLite engine, so they do not depend on the project's models.
Fixture names are prefixed with ``crud_`` on purpose, so they never shadow the
project-level ``session`` / ``engine`` fixtures used by the project-model tests.

NOTE: If the tests directory already has a conftest.py, merge this file into it.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from src.app.database.views_db.services.crud_service import CRUDService

# ---------------------------------------------------------------------------
# Test models (private declarative base -> no clash with project tables)
# ---------------------------------------------------------------------------


class _Base(DeclarativeBase):
    pass


class Widget(_Base):
    """Single integer primary key plus two independent unique columns."""

    __tablename__ = "crud_test_widget"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    code: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)
    qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Pair(_Base):
    """Composite primary key (lang, title); used for the bulk upsert tests."""

    __tablename__ = "crud_test_pair"

    lang: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(100), primary_key=True)
    views: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Renamed(_Base):
    """Attribute names differ from column names (``pk_attr`` -> ``id``, ``label`` -> ``name``)."""

    __tablename__ = "crud_test_renamed"

    pk_attr: Mapped[int] = mapped_column("id", Integer, primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column("name", String(50))


class WidgetService(CRUDService[Widget]):
    model = Widget


class PairService(CRUDService[Pair]):
    model = Pair


class RenamedService(CRUDService[Renamed]):
    model = Renamed


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def crud_models() -> SimpleNamespace:
    """Namespace with the test models and their service classes."""
    return SimpleNamespace(
        Widget=Widget,
        Pair=Pair,
        Renamed=Renamed,
        WidgetService=WidgetService,
        PairService=PairService,
        RenamedService=RenamedService,
    )


@pytest.fixture
def crud_engine():
    engine = create_engine("sqlite:///:memory:")
    _Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def crud_session(crud_engine):
    with Session(crud_engine) as session:
        yield session


@pytest.fixture
def widget_service(crud_session) -> WidgetService:
    return WidgetService(crud_session)


@pytest.fixture
def pair_service(crud_session) -> PairService:
    return PairService(crud_session)


@pytest.fixture
def renamed_service(crud_session) -> RenamedService:
    return RenamedService(crud_session)


@pytest.fixture
def make_mock_session():
    """Factory for a MagicMock session that reports the given dialect name."""

    def _make(dialect_name: str = "sqlite", rowcount: int = 2) -> MagicMock:
        session = MagicMock()
        session.get_bind.return_value.dialect.name = dialect_name
        session.execute.return_value.rowcount = rowcount
        return session

    return _make
