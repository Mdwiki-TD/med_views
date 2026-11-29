"""
Tests for CRUDServiceHelper (crud_service/helper.py): validation and dialect helpers.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from src.app.database.views_db.crud_service import CRUDServiceHelper


class _Helper(CRUDServiceHelper):
    """Minimal concrete helper: only needs a ``session`` attribute."""

    def __init__(self, session) -> None:
        self.session = session


def _mock_session(dialect_name: str) -> MagicMock:
    session = MagicMock()
    session.get_bind.return_value.dialect.name = dialect_name
    return session


# ---------------------------------------------------------------------------
# validate_or_raise
# ---------------------------------------------------------------------------


class TestValidateOrRaise:
    def test_no_kwargs_is_noop(self):
        assert CRUDServiceHelper.validate_or_raise() is None

    def test_truthy_values_pass(self):
        CRUDServiceHelper.validate_or_raise(name="x", count=1, items=[1], data={"a": 1}, flag=True)

    @pytest.mark.parametrize("empty", [None, 0, "", [], {}, False])
    def test_empty_values_raise_by_default(self, empty):
        with pytest.raises(ValueError, match="Field is required"):
            CRUDServiceHelper.validate_or_raise(field=empty)

    @pytest.mark.parametrize("empty", [0, "", [], {}, False])
    def test_match_empty_false_allows_falsy_values(self, empty):
        CRUDServiceHelper.validate_or_raise(False, field=empty)

    def test_match_empty_false_still_rejects_none(self):
        with pytest.raises(ValueError, match="Field is required"):
            CRUDServiceHelper.validate_or_raise(False, field=None)

    def test_match_empty_can_be_passed_by_keyword(self):
        CRUDServiceHelper.validate_or_raise(_match_empty=False, field=0)

    def test_message_uses_capitalize(self):
        # str.capitalize() upper-cases the first letter and lower-cases the rest.
        with pytest.raises(ValueError, match="User_id is required"):
            CRUDServiceHelper.validate_or_raise(uSER_ID=None)

    def test_reports_first_failing_argument(self):
        with pytest.raises(ValueError, match="Second is required"):
            CRUDServiceHelper.validate_or_raise(first="ok", second="", third=None)

    def test_callable_on_instance_and_class(self):
        helper = _Helper(MagicMock())
        helper.validate_or_raise(a=1)
        with pytest.raises(ValueError):
            helper.validate_or_raise(a=None)

    def test_is_static(self):
        assert isinstance(CRUDServiceHelper.__dict__["validate_or_raise"], staticmethod)


# ---------------------------------------------------------------------------
# dialect detection
# ---------------------------------------------------------------------------


class TestDialectHelpers:
    def test_dialect_name_is_a_property(self):
        assert isinstance(CRUDServiceHelper.dialect_name, property)

    def test_dialect_name_reads_session_bind(self):
        assert _Helper(_mock_session("sqlite")).dialect_name == "sqlite"

    @pytest.mark.parametrize(
        ("name", "is_sqlite", "is_mysql"),
        [
            ("sqlite", True, False),
            ("mysql", False, True),
            ("mariadb", False, True),
            ("postgresql", False, False),
            ("oracle", False, False),
        ],
    )
    def test_detection(self, name, is_sqlite, is_mysql):
        helper = _Helper(_mock_session(name))
        assert helper._is_sqlite() is is_sqlite
        assert helper._is_mysql() is is_mysql

    def test_dialect_is_read_on_every_call(self):
        # The dialect is not cached: switching the bind is reflected immediately.
        session = _mock_session("sqlite")
        helper = _Helper(session)
        assert helper._is_sqlite() is True
        session.get_bind.return_value.dialect.name = "mysql"
        assert helper._is_sqlite() is False
        assert helper._is_mysql() is True

    def test_without_session_raises_attribute_error(self):
        # `session` is only a type annotation on the helper; the concrete class must set it.
        with pytest.raises(AttributeError):
            CRUDServiceHelper()._is_sqlite()

    def test_real_sqlite_session(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with Session(engine) as session:
                helper = _Helper(session)
                assert helper.dialect_name == "sqlite"
                assert helper._is_sqlite() is True
                assert helper._is_mysql() is False
        finally:
            engine.dispose()


# ---------------------------------------------------------------------------
# _year_sql
# ---------------------------------------------------------------------------


class TestYearSql:
    def test_sqlite_fragment(self):
        helper = _Helper(_mock_session("sqlite"))
        assert helper._year_sql("created_at") == "CAST(strftime('%Y', created_at) AS INTEGER)"

    @pytest.mark.parametrize("name", ["mysql", "mariadb", "postgresql"])
    def test_non_sqlite_fragment(self, name):
        helper = _Helper(_mock_session(name))
        assert helper._year_sql("created_at") == "YEAR(created_at)"

    def test_column_is_interpolated_verbatim(self):
        helper = _Helper(_mock_session("mysql"))
        assert helper._year_sql("t.dt") == "YEAR(t.dt)"

    def test_sqlite_fragment_executes_on_real_engine(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with Session(engine) as session:
                helper = _Helper(session)
                fragment = helper._year_sql("'2024-05-17'")
                assert session.execute(text(f"SELECT {fragment}")).scalar_one() == 2024
        finally:
            engine.dispose()
