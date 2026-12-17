"""
Tests for CRUDServiceHelper: validation and dialect helpers.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from src.app.database.views_db.services.crud_service import CRUDService, CRUDServiceHelper


def _helper(session) -> CRUDServiceHelper:
    helper = CRUDServiceHelper()
    helper.session = session
    return helper


# ---------------------------------------------------------------------------
# validate_or_raise
# ---------------------------------------------------------------------------


class TestValidateOrRaise:
    def test_valid_values_pass(self):
        assert CRUDServiceHelper.validate_or_raise(name="x", count=1, items=[1]) is None

    def test_no_kwargs_is_noop(self):
        assert CRUDServiceHelper.validate_or_raise() is None

    @pytest.mark.parametrize("value", [None, 0, 0.0, "", [], {}, False])
    def test_falsy_values_rejected_by_default(self, value):
        with pytest.raises(ValueError, match=r"^Name is required$"):
            CRUDServiceHelper.validate_or_raise(name=value)

    def test_message_uses_capitalized_kwarg_name(self):
        # str.capitalize() lower-cases the rest and keeps underscores as-is.
        with pytest.raises(ValueError, match=r"^User_id is required$"):
            CRUDServiceHelper.validate_or_raise(user_id=None)

    def test_first_failing_argument_is_reported(self):
        with pytest.raises(ValueError, match=r"^B is required$"):
            CRUDServiceHelper.validate_or_raise(a=1, b=None, c=None)

    @pytest.mark.parametrize("value", [0, 0.0, "", [], {}, False])
    def test_match_empty_false_accepts_falsy_values(self, value):
        assert CRUDServiceHelper.validate_or_raise(False, name=value) is None

    def test_match_empty_false_still_rejects_none(self):
        with pytest.raises(ValueError, match=r"^Name is required$"):
            CRUDServiceHelper.validate_or_raise(False, name=None)

    def test_match_empty_can_be_passed_by_keyword_name(self):
        assert CRUDServiceHelper.validate_or_raise(_match_empty=False, qty=0) is None

    def test_available_on_class_instance_and_crud_service(self, widget_service):
        assert CRUDService.validate_or_raise(name="x") is None
        assert widget_service.validate_or_raise(name="x") is None
        with pytest.raises(ValueError, match="Sku is required"):
            widget_service.validate_or_raise(sku="")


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
    def test_detection(self, make_mock_session, name, is_sqlite, is_mysql):
        helper = _helper(make_mock_session(name))
        assert helper.dialect_name == name
        assert helper._is_sqlite() is is_sqlite
        assert helper._is_mysql() is is_mysql

    def test_dialect_name_is_not_cached(self, make_mock_session):
        session = make_mock_session("sqlite")
        helper = _helper(session)
        assert helper.dialect_name == "sqlite"

        session.get_bind.return_value.dialect.name = "mysql"
        assert helper.dialect_name == "mysql"
        assert helper._is_mysql() is True

    def test_real_sqlite_session(self, crud_session):
        helper = _helper(crud_session)
        assert helper.dialect_name == "sqlite"
        assert helper._is_sqlite() is True
        assert helper._is_mysql() is False

    def test_available_on_crud_service(self, widget_service):
        assert widget_service.dialect_name == "sqlite"
        assert widget_service._is_sqlite() is True
        assert widget_service._is_mysql() is False


# ---------------------------------------------------------------------------
# _year_sql
# ---------------------------------------------------------------------------


class TestYearSql:
    def test_sqlite_fragment(self, make_mock_session):
        helper = _helper(make_mock_session("sqlite"))
        assert helper._year_sql("created_at") == "CAST(strftime('%Y', created_at) AS INTEGER)"

    @pytest.mark.parametrize("name", ["mysql", "mariadb", "postgresql"])
    def test_non_sqlite_fragment(self, make_mock_session, name):
        helper = _helper(make_mock_session(name))
        assert helper._year_sql("created_at") == "YEAR(created_at)"

    def test_sqlite_fragment_executes_on_real_sqlite(self, widget_service, crud_session):
        fragment = widget_service._year_sql("'2024-05-17'")
        year = crud_session.execute(text(f"SELECT {fragment}")).scalar_one()
        assert year == 2024
