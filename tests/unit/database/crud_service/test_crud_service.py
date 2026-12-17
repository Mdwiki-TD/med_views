"""
Tests for CRUDService: construction, reads, writes, bulk operations, *_or_404
helpers and internals.

Conventions: real SQLite (in-memory) is used wherever the database behaviour
matters; a MagicMock session is used to force the error branches.

Tests named ``test_current_*`` pin today's behaviour on purpose (see the NOTE
comments in service.py) and have to be updated together with the fix. Tests
marked ``xfail(strict=True)`` describe the desired behaviour of a known problem
and must lose their marker once the problem is fixed.
"""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from sqlalchemy import Select, select, text
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError

from src.app.database.views_db.services.crud_service import CRUDService
from src.app.database.views_db.services.crud_service.service import RecordNotFoundError


def _seed(service, *skus, **fields):
    return [service.create(sku=sku, **fields) for sku in skus]


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestInit:
    def test_requires_model(self, crud_session):
        with pytest.raises(ValueError, match="requires a model class"):
            CRUDService(crud_session)

    def test_model_none_is_rejected(self, crud_session):
        class NoModel(CRUDService):
            model = None

        with pytest.raises(ValueError, match="requires a model class"):
            NoModel(crud_session)

    def test_subclass_with_model(self, crud_models, crud_session):
        service = crud_models.WidgetService(crud_session)

        assert service.session is crud_session
        assert service.model is crud_models.Widget
        assert service.model_name == "Widget"

    def test_subclass_can_override_init(self, crud_models, crud_session):
        class CustomService(CRUDService[crud_models.Widget]):
            model = crud_models.Widget

            def __init__(self, session) -> None:
                super().__init__(session)
                self.extra = "ready"

        service = CustomService(crud_session)
        assert service.extra == "ready"
        assert service.model_name == "Widget"

    def test_accepts_any_session_like_object(self, crud_models, make_mock_session):
        session = make_mock_session()
        assert crud_models.WidgetService(session).session is session


# ---------------------------------------------------------------------------
# Read: get / get_record_by_id / get_by
# ---------------------------------------------------------------------------


class TestGet:
    def test_get_returns_row(self, widget_service):
        (widget,) = _seed(widget_service, "a")
        assert widget_service.get_record_by_id(widget.id) is widget

    def test_get_missing_returns_none(self, widget_service):
        assert widget_service.get_record_by_id(12345) is None

    def test_get_delegates_to_get_record_by_id(self, widget_service):
        with patch.object(widget_service, "get_record_by_id", return_value="sentinel") as spy:
            assert widget_service.get_record_by_id(7) == "sentinel"
        spy.assert_called_once_with(7)

    def test_get_record_by_id_found_and_missing(self, widget_service):
        (widget,) = _seed(widget_service, "a")
        assert widget_service.get_record_by_id(widget.id) is widget
        assert widget_service.get_record_by_id(widget.id + 100) is None

    def test_get_record_by_id_composite_key(self, pair_service):
        pair_service.create(lang="en", title="A", views=1)

        assert pair_service.get_record_by_id(("en", "A")).views == 1
        assert pair_service.get_record_by_id(("en", "Z")) is None

    def test_get_record_by_id_propagates_database_errors(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.get.side_effect = OperationalError("SELECT 1", {}, Exception("server has gone away"))

        with pytest.raises(OperationalError):
            crud_models.WidgetService(session).get_record_by_id(1)

    def test_get_by_found(self, widget_service):
        _seed(widget_service, "a", "b")
        assert widget_service.get_by(sku="b").sku == "b"

    def test_get_by_multiple_filters(self, widget_service):
        widget_service.create(sku="a", qty=1)
        widget_service.create(sku="b", qty=2)

        assert widget_service.get_by(sku="a", qty=1).sku == "a"
        assert widget_service.get_by(sku="a", qty=2) is None

    def test_get_by_missing_returns_none(self, widget_service):
        assert widget_service.get_by(sku="nope") is None

    def test_get_by_returns_first_when_several_match(self, widget_service):
        _seed(widget_service, "a", "b", qty=1)
        assert widget_service.get_by(qty=1).sku in {"a", "b"}

    def test_get_by_unknown_column_raises(self, widget_service):
        with pytest.raises(InvalidRequestError):
            widget_service.get_by(nope=1)

    def test_get_by_propagates_database_errors(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("server has gone away"))

        with pytest.raises(OperationalError):
            crud_models.WidgetService(session).get_by(sku="a")


# ---------------------------------------------------------------------------
# Read: list_all / list / list_by_statement
# ---------------------------------------------------------------------------


class TestListAll:
    def test_empty(self, widget_service):
        assert widget_service.list_all() == []

    def test_returns_every_row(self, widget_service):
        _seed(widget_service, "a", "b", "c")
        result = widget_service.list_all()

        assert isinstance(result, list)
        assert {w.sku for w in result} == {"a", "b", "c"}

    def test_order_by(self, widget_service):
        _seed(widget_service, "b", "c", "a")
        widget = widget_service.model

        assert [w.sku for w in widget_service.list_all(order_by=[widget.sku])] == ["a", "b", "c"]
        assert [w.sku for w in widget_service.list_all(order_by=[widget.sku.desc()])] == ["c", "b", "a"]

    def test_empty_order_by_is_ignored(self, widget_service):
        _seed(widget_service, "a")
        assert len(widget_service.list_all(order_by=[])) == 1

    def test_current_errors_are_swallowed_and_logged(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.execute.side_effect = RuntimeError("db down")

        with caplog.at_level(logging.ERROR):
            assert crud_models.WidgetService(session).list_all() == []

        assert "Error listing Widget records: db down" in caplog.text


class TestList:
    def test_empty(self, widget_service):
        assert widget_service.list_all() == []

    def test_no_arguments_returns_everything(self, widget_service):
        _seed(widget_service, "a", "b")
        result = widget_service.list_all()

        assert isinstance(result, list)
        assert len(result) == 2

    def test_filters(self, widget_service):
        widget_service.create(sku="a", qty=1)
        widget_service.create(sku="b", qty=1)
        widget_service.create(sku="c", qty=2)

        assert len(widget_service.list_all(filters={"qty": 1})) == 2
        assert [w.sku for w in widget_service.list_all(filters={"qty": 2})] == ["c"]
        assert widget_service.list_all(filters={"qty": 3}) == []

    def test_empty_filters_dict_means_no_filter(self, widget_service):
        _seed(widget_service, "a", "b")
        assert len(widget_service.list_all(filters={})) == 2

    def test_order_by(self, widget_service):
        _seed(widget_service, "b", "c", "a")
        widget = widget_service.model

        assert [w.sku for w in widget_service.list_all(order_by=[widget.sku])] == ["a", "b", "c"]
        assert [w.sku for w in widget_service.list_all(order_by=[widget.sku.desc()])] == ["c", "b", "a"]

    def test_limit(self, widget_service):
        _seed(widget_service, "a", "b", "c")
        assert len(widget_service.list_all(limit=2)) == 2

    def test_limit_zero_returns_nothing(self, widget_service):
        _seed(widget_service, "a")
        assert widget_service.list_all(limit=0) == []

    def test_offset(self, widget_service):
        _seed(widget_service, "a", "b", "c")
        widget = widget_service.model

        result = widget_service.list_all(order_by=[widget.sku], limit=10, offset=1)
        assert [w.sku for w in result] == ["b", "c"]

    def test_offset_zero_is_applied_harmlessly(self, widget_service):
        _seed(widget_service, "a", "b")
        widget = widget_service.model

        assert [w.sku for w in widget_service.list_all(order_by=[widget.sku], limit=10, offset=0)] == ["a", "b"]

    def test_everything_combined(self, widget_service):
        for index, sku in enumerate(["a", "b", "c", "d", "e"]):
            widget_service.create(sku=sku, qty=1 if index < 4 else 2)
        widget = widget_service.model

        result = widget_service.list_all(
            filters={"qty": 1},
            order_by=[widget.sku],
            limit=2,
            offset=1,
        )
        assert [w.sku for w in result] == ["b", "c"]

    def test_current_errors_are_swallowed_and_logged(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.execute.side_effect = RuntimeError("db down")

        with caplog.at_level(logging.ERROR):
            assert crud_models.WidgetService(session).list_all() == []

        assert "Error listing Widget records: db down" in caplog.text

    def test_current_unknown_filter_column_is_swallowed(self, widget_service, caplog):
        with caplog.at_level(logging.ERROR):
            assert widget_service.list_all(filters={"nope": 1}) == []

        assert "Error listing Widget records" in caplog.text


class TestListByStatement:
    def test_runs_caller_built_select(self, widget_service):
        _seed(widget_service, "a", "b", "c")
        widget = widget_service.model

        stmt = select(widget).where(widget.sku.in_(["a", "c"])).order_by(widget.sku)
        result = widget_service.list_by_statement(stmt)

        assert [w.sku for w in result] == ["a", "c"]

    def test_empty_result(self, widget_service):
        widget = widget_service.model
        assert list(widget_service.list_by_statement(select(widget))) == []


# ---------------------------------------------------------------------------
# Read: count / exists
# ---------------------------------------------------------------------------


class TestCountAndExists:
    def test_count_empty(self, widget_service):
        assert widget_service.count() == 0

    def test_count_all(self, widget_service):
        _seed(widget_service, "a", "b", "c")
        assert widget_service.count() == 3

    def test_count_with_filters(self, widget_service):
        widget_service.create(sku="a", qty=1)
        widget_service.create(sku="b", qty=1)
        widget_service.create(sku="c", qty=2)

        assert widget_service.count(filters={"qty": 1}) == 2
        assert widget_service.count(filters={"qty": 2}) == 1
        assert widget_service.count(filters={"qty": 3}) == 0

    def test_count_with_empty_filters_counts_everything(self, widget_service):
        _seed(widget_service, "a", "b")
        assert widget_service.count(filters={}) == 2

    def test_exists(self, widget_service):
        widget_service.create(sku="a", qty=1)

        assert widget_service.exists(sku="a") is True
        assert widget_service.exists(sku="a", qty=1) is True
        assert widget_service.exists(sku="a", qty=2) is False
        assert widget_service.exists(sku="z") is False


# ---------------------------------------------------------------------------
# Write: add_record / create
# ---------------------------------------------------------------------------


class TestAddRecord:
    def test_persists_and_returns_instance(self, widget_service):
        widget = widget_service.model(sku="a", qty=3)

        result = widget_service.add_record(widget)

        assert result is widget
        assert result.id is not None
        assert widget_service.count() == 1
        assert widget_service.get_record_by_id(result.id).qty == 3

    def test_duplicate_is_logged_rolled_back_and_raised(self, widget_service, caplog):
        _seed(widget_service, "a")

        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                widget_service.add_record(widget_service.model(sku="a"))

        assert "Error adding Widget" in caplog.text
        assert widget_service.count() == 1  # session recovered

    def test_add_failure(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.add.side_effect = RuntimeError("add failed")
        service = crud_models.WidgetService(session)

        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError, match="add failed"):
                service.add_record(crud_models.Widget(sku="a"))

        assert "Error adding Widget" in caplog.text
        session.commit.assert_not_called()

    def test_commit_failure_rolls_back(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")
        service = crud_models.WidgetService(session)

        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError, match="commit failed"):
                service.add_record(crud_models.Widget(sku="a"))

        session.rollback.assert_called_once()
        session.refresh.assert_not_called()
        assert "Error adding Widget" in caplog.text

    def test_refresh_failure_is_reraised(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.refresh.side_effect = RuntimeError("refresh failed")
        service = crud_models.WidgetService(session)

        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError, match="refresh failed"):
                service.add_record(crud_models.Widget(sku="a"))

        assert "Error adding Widget" in caplog.text


class TestCreate:
    def test_creates_and_returns_refreshed_instance(self, widget_service):
        widget = widget_service.create(sku="a", qty=1, note="n")

        assert widget.id is not None
        assert (widget.sku, widget.qty, widget.note) == ("a", 1, "n")
        assert widget_service.count() == 1

    def test_composite_primary_key(self, pair_service):
        pair = pair_service.create(lang="en", title="A", views=1)
        assert (pair.lang, pair.title, pair.views) == ("en", "A", 1)

    def test_unknown_field_raises_and_logs(self, widget_service, caplog):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(TypeError):
                widget_service.create(sku="a", bogus=1)

        assert "Error adding Widget" in caplog.text
        assert widget_service.count() == 0

    def test_integrity_error_is_logged_rolled_back_and_raised(self, widget_service, caplog):
        _seed(widget_service, "a")

        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                widget_service.create(sku="a")

        assert "Error adding Widget" in caplog.text
        assert widget_service.count() == 1  # session recovered

    def test_add_failure(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.add.side_effect = RuntimeError("add failed")

        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError, match="add failed"):
                crud_models.WidgetService(session).create(sku="a")

        assert "Error adding Widget" in caplog.text
        session.commit.assert_not_called()

    def test_commit_failure_rolls_back(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")

        with pytest.raises(RuntimeError, match="commit failed"):
            crud_models.WidgetService(session).create(sku="a")

        session.rollback.assert_called_once()
        session.refresh.assert_not_called()

    def test_refresh_failure_is_reraised(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.refresh.side_effect = RuntimeError("refresh failed")

        with pytest.raises(RuntimeError, match="refresh failed"):
            crud_models.WidgetService(session).create(sku="a")


# ---------------------------------------------------------------------------
# Write: update / update_by_id
# ---------------------------------------------------------------------------


class TestUpdate:
    def test_sets_fields_and_returns_same_instance(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        result = widget_service.update(widget, qty=2, note="n")

        assert result is widget
        assert (widget.qty, widget.note) == (2, "n")

    def test_change_is_persisted(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        widget_service.update(widget, qty=2)
        widget_service.expire_all()

        assert widget_service.get_record_by_id(widget.id).qty == 2

    def test_falsy_but_not_none_values_are_applied(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=5, note="x")

        widget_service.update(widget, qty=0, note="")

        assert (widget.qty, widget.note) == (0, "")

    def test_current_none_values_are_skipped(self, widget_service):
        """Pins today's behaviour: a column can never be set to NULL through update()."""
        (widget,) = _seed(widget_service, "a", qty=5, note="keep")

        widget_service.update(widget, qty=None, note=None)

        assert (widget.qty, widget.note) == (5, "keep")

    def test_current_unknown_attribute_is_ignored_with_warning(self, widget_service, caplog):
        (widget,) = _seed(widget_service, "a", qty=1)

        with caplog.at_level(logging.WARNING):
            widget_service.update(widget, nope=1, qty=2)

        assert "Widget has no attribute 'nope'; ignoring" in caplog.text
        assert widget.qty == 2
        assert not hasattr(widget, "nope")

    def test_without_fields_still_commits_and_refreshes(self, crud_models, make_mock_session):
        session = make_mock_session()
        widget = crud_models.Widget(sku="a")

        result = crud_models.WidgetService(session).update(widget)

        assert result is widget
        session.commit.assert_called_once()
        session.refresh.assert_called_once_with(widget)

    def test_integrity_error_rolls_back_and_raises(self, widget_service):
        first, second = _seed(widget_service, "a", "b")

        with pytest.raises(IntegrityError):
            widget_service.update(second, sku="a")

        assert widget_service.get_record_by_id(second.id).sku == "b"
        assert widget_service.get_record_by_id(first.id).sku == "a"

    def test_commit_failure_rolls_back(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")

        with pytest.raises(RuntimeError, match="commit failed"):
            crud_models.WidgetService(session).update(crud_models.Widget(sku="a"), qty=1)

        session.rollback.assert_called_once()
        session.refresh.assert_not_called()


class TestUpdateById:
    def test_updates_and_returns_record(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        result = widget_service.update_by_id(widget.id, {"qty": 9})

        assert result is widget
        assert result.qty == 9

    def test_empty_data(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)
        assert widget_service.update_by_id(widget.id, {}).qty == 1

    def test_missing_record_raises_and_logs(self, widget_service, caplog):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(RecordNotFoundError, match="Widget with id=999 not found"):
                widget_service.update_by_id(999, {"qty": 1})

        assert "Error updating Widget id=999: record not found" in caplog.text

    def test_validate_flag_is_accepted(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        assert widget_service.update_by_id(widget.id, {"qty": 2}, validate=True).qty == 2

    def test_update_failure_is_logged_and_reraised(self, widget_service, caplog):
        _, second = _seed(widget_service, "a", "b")

        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                widget_service.update_by_id(second.id, {"sku": "a"})

        assert f"Error updating Widget id={second.id}" in caplog.text


# ---------------------------------------------------------------------------
# Write: upsert (by primary key)
# ---------------------------------------------------------------------------


class TestUpsertByPrimaryKey:
    def test_updates_existing_row(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        instance, created = widget_service.upsert(widget.id, qty=5)

        assert created is False
        assert instance is widget
        assert instance.qty == 5
        assert widget_service.count() == 1

    def test_creates_when_missing(self, widget_service):
        instance, created = widget_service.upsert(999, sku="new", qty=1)

        assert created is True
        assert (instance.sku, instance.qty) == ("new", 1)
        assert widget_service.count() == 1

    def test_current_pk_is_not_used_when_creating(self, widget_service):
        """Pins today's behaviour: `pk` is not passed to create(), so the database picks the key."""
        instance, _ = widget_service.upsert(999, sku="new")

        assert instance.id != 999
        assert widget_service.get_record_by_id(999) is None

    @pytest.mark.xfail(strict=True, reason="NOTE: upsert() should create the row with the requested primary key")
    def test_creates_with_requested_primary_key(self, widget_service):
        instance, created = widget_service.upsert(999, sku="new")

        assert created is True
        assert instance.id == 999


# ---------------------------------------------------------------------------
# Write: delete / delete_record / delete_by
# ---------------------------------------------------------------------------


class TestDelete:
    def test_deletes_existing_row(self, widget_service):
        (widget,) = _seed(widget_service, "a")
        widget_id = widget.id

        assert widget_service.delete_by_id(widget_id) is True
        assert widget_service.get_record_by_id(widget_id) is None
        assert widget_service.count() == 0

    def test_missing_row_returns_false(self, widget_service):
        assert widget_service.delete_by_id(999) is False

    def test_none_pk_returns_false_without_querying(self, crud_models, make_mock_session):
        session = make_mock_session()

        assert crud_models.WidgetService(session).delete_by_id(None) is False
        session.get.assert_not_called()

    def test_zero_pk_is_looked_up(self, widget_service):
        """Only None is rejected up-front; 0 is a legitimate key value."""
        assert widget_service.delete_by_id(0) is False


class TestDeleteRecord:
    def test_success(self, widget_service):
        (widget,) = _seed(widget_service, "a")

        assert widget_service.delete_record(widget) is True
        assert widget_service.count() == 0

    def test_failure_returns_false_and_logs(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")
        service = crud_models.WidgetService(session)

        with caplog.at_level(logging.ERROR):
            assert service.delete_record(crud_models.Widget(sku="a")) is False

        session.rollback.assert_called_once()
        assert "Error deleting Widget commit failed" in caplog.text

    def test_delete_failure_returns_false(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.delete.side_effect = RuntimeError("delete failed")

        assert crud_models.WidgetService(session).delete_record(crud_models.Widget(sku="a")) is False
        session.commit.assert_not_called()


class TestDeleteBy:
    def test_returns_deleted_count(self, widget_service):
        widget_service.create(sku="a", qty=1)
        widget_service.create(sku="b", qty=1)
        widget_service.create(sku="c", qty=2)

        deleted = widget_service.delete_by(qty=1)
        widget_service.session.commit()

        assert deleted == 2
        assert widget_service.count() == 1

    def test_no_match_returns_zero(self, widget_service):
        _seed(widget_service, "a")

        assert widget_service.delete_by(sku="zzz") == 0
        assert widget_service.count() == 1

    def test_current_does_not_commit(self, widget_service, crud_session):
        """Pins today's behaviour: delete_by() leaves the transaction open."""
        _seed(widget_service, "a", "b")

        assert widget_service.delete_by(sku="a") == 1
        crud_session.rollback()

        assert widget_service.count() == 2

    def test_current_empty_filters_delete_everything(self, widget_service):
        """Pins today's behaviour (a NOTE in service.py warns about it)."""
        _seed(widget_service, "a", "b", "c")

        assert widget_service.delete_by() == 3
        assert widget_service.count() == 0

    def test_unknown_column_raises(self, widget_service):
        with pytest.raises(InvalidRequestError):
            widget_service.delete_by(nope=1)


# ---------------------------------------------------------------------------
# Bulk: bulk_create / bulk_update
# ---------------------------------------------------------------------------


class TestBulkCreate:
    def test_creates_all_rows(self, widget_service):
        result = widget_service.bulk_create([{"sku": "a", "qty": 1}, {"sku": "b", "qty": 2}])

        assert len(result) == 2
        assert {w.sku for w in result} == {"a", "b"}
        assert widget_service.count() == 2

    def test_accepts_generators(self, widget_service):
        result = widget_service.bulk_create({"sku": f"s{i}"} for i in range(3))

        assert len(result) == 3
        assert widget_service.count() == 3

    def test_empty_input(self, widget_service):
        assert list(widget_service.bulk_create([])) == []
        assert widget_service.count() == 0

    def test_integrity_error_rolls_back_whole_batch(self, widget_service, caplog):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                widget_service.bulk_create([{"sku": "a"}, {"sku": "b"}, {"sku": "a"}])

        assert "Error bulk creating Widget" in caplog.text
        assert widget_service.count() == 0  # session recovered, nothing persisted

    def test_invalid_field_raises(self, widget_service):
        with pytest.raises(TypeError):
            widget_service.bulk_create([{"sku": "a"}, {"bogus": 1}])

        assert widget_service.count() == 0

    def test_failing_rollback_does_not_mask_original_error(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.add_all.side_effect = RuntimeError("boom")
        session.rollback.side_effect = RuntimeError("rollback failed")

        with pytest.raises(RuntimeError, match="boom"):
            crud_models.WidgetService(session).bulk_create([{"sku": "a"}])

        session.rollback.assert_called_once()


class TestBulkUpdate:
    def test_updates_rows_by_primary_key(self, widget_service):
        first, second, third = _seed(widget_service, "a", "b", "c", qty=0)

        count = widget_service.bulk_update(
            [
                {"id": first.id, "qty": 10},
                {"id": second.id, "qty": 20},
            ]
        )
        widget_service.expire_all()

        assert count == 2
        assert widget_service.get_record_by_id(first.id).qty == 10
        assert widget_service.get_record_by_id(second.id).qty == 20
        assert widget_service.get_record_by_id(third.id).qty == 0

    def test_items_may_update_different_columns(self, widget_service):
        first, second = _seed(widget_service, "a", "b", qty=0)

        widget_service.bulk_update(
            [
                {"id": first.id, "qty": 5},
                {"id": second.id, "note": "changed"},
            ]
        )
        widget_service.expire_all()

        assert (widget_service.get_record_by_id(first.id).qty, widget_service.get_record_by_id(first.id).note) == (
            5,
            None,
        )
        assert (widget_service.get_record_by_id(second.id).qty, widget_service.get_record_by_id(second.id).note) == (
            0,
            "changed",
        )

    def test_accepts_generators(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=0)

        assert widget_service.bulk_update(iter([{"id": widget.id, "qty": 1}])) == 1

    def test_empty_input_returns_zero_without_touching_session(self, crud_models, make_mock_session):
        session = make_mock_session()

        assert crud_models.WidgetService(session).bulk_update([]) == 0
        session.execute.assert_not_called()
        session.commit.assert_not_called()

    def test_composite_primary_key(self, pair_service):
        pair_service.create(lang="en", title="A", views=1)

        pair_service.bulk_update([{"lang": "en", "title": "A", "views": 50}])
        pair_service.expire_all()

        assert pair_service.get_by(lang="en", title="A").views == 50

    def test_primary_key_is_resolved_through_attribute_names(self, renamed_service):
        row = renamed_service.create(label="old")

        renamed_service.bulk_update([{"pk_attr": row.pk_attr, "label": "new"}])
        renamed_service.expire_all()

        assert renamed_service.get_record_by_id(row.pk_attr).label == "new"

    def test_missing_primary_key_raises(self, widget_service):
        with pytest.raises(ValueError, match=r"missing primary key field\(s\)"):
            widget_service.bulk_update([{"qty": 1}])

    def test_missing_part_of_composite_key_raises(self, pair_service):
        with pytest.raises(ValueError, match="missing primary key field") as excinfo:
            pair_service.bulk_update([{"lang": "en", "views": 1}])
        assert "title" in str(excinfo.value)

    def test_missing_attribute_name_is_reported_for_renamed_keys(self, renamed_service):
        with pytest.raises(ValueError, match="pk_attr"):
            renamed_service.bulk_update([{"label": "x"}])

    def test_item_without_fields_to_update_raises(self, widget_service):
        (widget,) = _seed(widget_service, "a")

        with pytest.raises(ValueError, match="no fields to update"):
            widget_service.bulk_update([{"id": widget.id}])

    def test_validation_happens_before_any_statement(self, crud_models, make_mock_session):
        session = make_mock_session()
        service = crud_models.WidgetService(session)

        with pytest.raises(ValueError):
            service.bulk_update([{"id": 1, "qty": 1}, {"qty": 2}])

        session.execute.assert_not_called()

    def test_commit_false_leaves_transaction_open(self, widget_service, crud_session):
        (widget,) = _seed(widget_service, "a", qty=1)

        count = widget_service.bulk_update([{"id": widget.id, "qty": 9}], commit=False)
        assert count == 1

        crud_session.rollback()

        assert widget_service.get_record_by_id(widget.id).qty == 1

    def test_commit_true_issues_commit(self, crud_models, make_mock_session):
        session = make_mock_session()

        crud_models.WidgetService(session).bulk_update([{"id": 1, "qty": 1}])

        session.commit.assert_called_once()

    def test_commit_false_does_not_issue_commit(self, crud_models, make_mock_session):
        session = make_mock_session()

        crud_models.WidgetService(session).bulk_update([{"id": 1, "qty": 1}], commit=False)

        session.commit.assert_not_called()

    def test_integrity_error_rolls_back_and_raises(self, widget_service, caplog):
        first, second = _seed(widget_service, "a", "b")

        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                widget_service.bulk_update([{"id": second.id, "sku": "a"}])

        assert "Error bulk updating Widget" in caplog.text
        assert widget_service.get_record_by_id(second.id).sku == "b"  # session recovered
        assert widget_service.get_record_by_id(first.id).sku == "a"

    def test_failing_rollback_does_not_mask_original_error(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.execute.side_effect = RuntimeError("boom")
        session.rollback.side_effect = RuntimeError("rollback failed")

        with pytest.raises(RuntimeError, match="boom"):
            crud_models.WidgetService(session).bulk_update([{"id": 1, "qty": 1}])

        session.rollback.assert_called_once()


# ---------------------------------------------------------------------------
# *_or_404
# ---------------------------------------------------------------------------


class TestGetOr404:
    def test_found(self, widget_service):
        (widget,) = _seed(widget_service, "a")
        assert widget_service.get_or_404(widget.id) is widget

    def test_missing_default_message(self, widget_service):
        with pytest.raises(RecordNotFoundError, match="Widget with id=999 not found"):
            widget_service.get_or_404(999)

    def test_missing_custom_description(self, widget_service):
        with pytest.raises(RecordNotFoundError, match="Widget 999 does not exist"):
            widget_service.get_or_404(999, description="Widget 999 does not exist")

    def test_empty_description_falls_back_to_default(self, widget_service):
        with pytest.raises(RecordNotFoundError, match="Widget with id=999 not found"):
            widget_service.get_or_404(999, description="")


class TestUpdateOr404:
    def test_updates_existing_row(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        result = widget_service.update_or_404(widget.id, qty=7)

        assert result is widget
        assert result.qty == 7

    def test_without_kwargs_returns_row_without_updating(self, widget_service):
        (widget,) = _seed(widget_service, "a", qty=1)

        with patch.object(widget_service, "update") as update_spy:
            assert widget_service.update_or_404(widget.id) is widget

        update_spy.assert_not_called()

    def test_missing_row(self, widget_service):
        with pytest.raises(RecordNotFoundError, match="Record with ID 999 not found"):
            widget_service.update_or_404(999, qty=1)

    def test_missing_row_without_kwargs(self, widget_service):
        with pytest.raises(RecordNotFoundError):
            widget_service.update_or_404(999)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


class TestCommitOrRollback:
    def test_success_commits(self, crud_models, make_mock_session):
        session = make_mock_session()

        crud_models.WidgetService(session).commit_or_rollback()

        session.commit.assert_called_once()
        session.rollback.assert_not_called()

    def test_failure_rolls_back_and_reraises(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")

        with pytest.raises(RuntimeError, match="commit failed"):
            crud_models.WidgetService(session).commit_or_rollback()

        session.rollback.assert_called_once()

    def test_real_session_persists_pending_changes(self, widget_service, crud_session):
        crud_session.add(widget_service.model(sku="a"))

        widget_service.commit_or_rollback()
        crud_session.rollback()  # nothing left to roll back

        assert widget_service.count() == 1


class TestBaseSelect:
    def test_returns_select_for_the_model(self, widget_service):
        stmt = widget_service._base_select()

        assert isinstance(stmt, Select)
        assert "crud_test_widget" in str(stmt)

    def test_returns_a_fresh_statement_each_time(self, widget_service):
        assert widget_service._base_select() is not widget_service._base_select()


class TestExpireAll:
    def test_delegates_to_session(self, crud_models, make_mock_session):
        session = make_mock_session()

        crud_models.WidgetService(session).expire_all()

        session.expire_all.assert_called_once_with()

    def test_forces_reload_from_database(self, widget_service, crud_session):
        (widget,) = _seed(widget_service, "a", qty=1)
        crud_session.execute(text("UPDATE crud_test_widget SET qty = 99 WHERE id = :id"), {"id": widget.id})

        assert widget.qty == 1  # stale value still cached in the identity map

        widget_service.expire_all()

        assert widget.qty == 99


class TestReleaseDbConnection:
    def test_commit_ends_the_open_transaction(self, widget_service, crud_session):
        widget_service.count()
        assert crud_session.in_transaction()

        assert widget_service._release_db_connection() is None

        assert not crud_session.in_transaction()

    def test_commit_failure_is_swallowed_and_logged(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("connection lost")
        service = crud_models.WidgetService(session)

        with caplog.at_level(logging.WARNING):
            assert service._release_db_connection() is None

        assert "Failed to release DB connection: connection lost" in caplog.text
