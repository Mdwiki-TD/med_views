"""
Tests for CRUDUpsertService (reached through CRUDService): upsert_by, the
dialect-aware bulk upserts and their internal helpers.

Conventions used in this file:

* MySQL paths are verified with a mocked session by compiling the statement that
  the service hands to ``session.execute``. SQLite paths run against a real
  in-memory engine.
* ``pytest.mark.xfail(strict=True)`` marks the *desired* behaviour of a known
  problem (see the ``TODO(bug)`` / ``TODO`` comments in upsert.py). The test is
  expected to fail today; once the problem is fixed it XPASSes, which strict mode
  turns into a failure, so the marker must be removed at that point.
* Tests named ``test_current_*`` pin today's behaviour on purpose and have to be
  updated together with the fix.
"""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from sqlalchemy.dialects import mysql, sqlite
from sqlalchemy.exc import IntegrityError

KEYS = ["lang", "title"]
DATA = [{"lang": "en", "title": "Foo", "views": 10}]


def _executed_stmt(session):
    session.execute.assert_called_once()
    return session.execute.call_args[0][0]


def _compile(session, dialect) -> str:
    """Compile the statement passed to session.execute with a real dialect."""
    return str(_executed_stmt(session).compile(dialect=dialect))


# ---------------------------------------------------------------------------
# upsert_by
# ---------------------------------------------------------------------------


class TestUpsertByValidation:
    def test_empty_keys_rejected(self, widget_service):
        with pytest.raises(ValueError, match="requires at least one non-empty key"):
            widget_service.upsert_by({}, qty=1)
        assert widget_service.count() == 0

    def test_overlapping_keys_and_fields_rejected(self, widget_service):
        with pytest.raises(ValueError, match="keys and fields overlap") as excinfo:
            widget_service.upsert_by({"sku": "a"}, sku="b")
        assert "sku" in str(excinfo.value)
        assert widget_service.count() == 0

    def test_validation_happens_before_any_query(self, crud_models, make_mock_session):
        session = make_mock_session()
        service = crud_models.WidgetService(session)

        with pytest.raises(ValueError):
            service.upsert_by({}, qty=1)
        with pytest.raises(ValueError):
            service.upsert_by({"sku": "a"}, sku="b")

        session.execute.assert_not_called()


class TestUpsertByCreateAndUpdate:
    def test_creates_when_missing(self, widget_service):
        instance, created = widget_service.upsert_by({"sku": "a"}, qty=5, note="hello")

        assert created is True
        assert instance.id is not None
        assert (instance.sku, instance.qty, instance.note) == ("a", 5, "hello")
        assert widget_service.count() == 1

    def test_updates_when_existing(self, widget_service):
        original = widget_service.create(sku="a", qty=1)

        instance, created = widget_service.upsert_by({"sku": "a"}, qty=7)

        assert created is False
        assert instance.id == original.id
        assert instance.sku == "a"  # identity columns are left untouched
        assert instance.qty == 7
        assert widget_service.count() == 1

    def test_update_is_persisted(self, widget_service):
        widget_service.create(sku="a", qty=1)
        widget_service.upsert_by({"sku": "a"}, qty=7)
        widget_service.expire_all()

        assert widget_service.get_by(sku="a").qty == 7

    def test_composite_keys(self, widget_service):
        first, created_first = widget_service.upsert_by({"sku": "a", "code": "c1"}, qty=1)
        second, created_second = widget_service.upsert_by({"sku": "a", "code": "c1"}, qty=2)
        other, created_other = widget_service.upsert_by({"sku": "a2", "code": "c1x"}, qty=3)

        assert (created_first, created_second, created_other) == (True, False, True)
        assert first.id == second.id
        assert other.id != first.id
        assert second.qty == 2
        assert widget_service.count() == 2

    def test_only_keys_without_fields(self, widget_service):
        _, created_first = widget_service.upsert_by({"sku": "a"})
        instance, created_second = widget_service.upsert_by({"sku": "a"})

        assert (created_first, created_second) == (True, False)
        assert instance.sku == "a"

    def test_falsy_but_not_none_values_are_applied(self, widget_service):
        widget_service.create(sku="a", qty=5, note="x")

        instance, _ = widget_service.upsert_by({"sku": "a"}, qty=0, note="")

        assert instance.qty == 0
        assert instance.note == ""

    def test_current_none_values_do_not_overwrite_existing_columns(self, widget_service):
        """Pins today's behaviour: update() skips None, so NULL can never be written."""
        widget_service.create(sku="a", qty=5, note="keep")

        instance, created = widget_service.upsert_by({"sku": "a"}, qty=None, note=None)

        assert created is False
        assert (instance.qty, instance.note) == (5, "keep")

    def test_create_receives_merged_keys_and_fields(self, widget_service):
        with (
            patch.object(widget_service, "create", wraps=widget_service.create) as create_spy,
            patch.object(widget_service, "update", wraps=widget_service.update) as update_spy,
        ):
            widget_service.upsert_by({"sku": "a"}, qty=1)

        create_spy.assert_called_once_with(sku="a", qty=1)
        update_spy.assert_not_called()

    def test_update_receives_only_fields(self, widget_service):
        widget_service.create(sku="a", qty=1)

        with (
            patch.object(widget_service, "create", wraps=widget_service.create) as create_spy,
            patch.object(widget_service, "update", wraps=widget_service.update) as update_spy,
        ):
            widget_service.upsert_by({"sku": "a"}, qty=2)

        create_spy.assert_not_called()
        update_spy.assert_called_once()
        assert update_spy.call_args.kwargs == {"qty": 2}

    def test_non_integrity_errors_from_create_propagate(self, widget_service):
        with pytest.raises(TypeError):
            widget_service.upsert_by({"sku": "a"}, bogus_column=1)
        assert widget_service.count() == 0


class TestUpsertByRaceHandling:
    def test_integrity_error_race_falls_back_to_update(self, widget_service, monkeypatch):
        """Simulates a concurrent insert: the first lookup misses, the retry finds the row."""
        existing = widget_service.create(sku="a", qty=1)
        real_get_by = widget_service.get_by
        calls = {"n": 0}

        def flaky_get_by(**filters):
            calls["n"] += 1
            return None if calls["n"] == 1 else real_get_by(**filters)

        monkeypatch.setattr(widget_service, "get_by", flaky_get_by)

        instance, created = widget_service.upsert_by({"sku": "a"}, qty=99)

        assert created is False
        assert calls["n"] == 2
        assert instance.id == existing.id
        assert instance.qty == 99
        assert widget_service.count() == 1

    def test_unrelated_integrity_error_is_reraised(self, widget_service):
        """The unique violation comes from `code`, not from the lookup keys -> no row appears on retry."""
        widget_service.create(sku="a", code="dup")

        with pytest.raises(IntegrityError):
            widget_service.upsert_by({"sku": "b"}, code="dup")

        # The session must still be usable after the failure.
        assert widget_service.count() == 1
        assert widget_service.get_by(sku="b") is None

    def test_retry_lookup_uses_same_keys(self, widget_service):
        widget_service.create(sku="a", code="dup")
        with patch.object(widget_service, "get_by", wraps=widget_service.get_by) as get_by_spy:
            with pytest.raises(IntegrityError):
                widget_service.upsert_by({"sku": "b"}, code="dup")

        assert [call.kwargs for call in get_by_spy.call_args_list] == [{"sku": "b"}, {"sku": "b"}]


# ---------------------------------------------------------------------------
# bulk_upsert_do_nothing
# ---------------------------------------------------------------------------


class TestBulkUpsertDoNothingStatements:
    def test_empty_items_is_noop_without_touching_session(self, crud_models, make_mock_session):
        session = make_mock_session("mysql")
        service = crud_models.PairService(session)

        assert service.bulk_upsert_do_nothing([], index_elements=KEYS) == 0
        session.execute.assert_not_called()
        session.commit.assert_not_called()

    def test_empty_items_wins_over_unsupported_dialect(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("postgresql"))
        assert service.bulk_upsert_do_nothing([], index_elements=KEYS) == 0

    def test_sqlite_statement(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        rowcount = service.bulk_upsert_do_nothing(DATA, index_elements=KEYS)

        assert rowcount == 2
        sql = _compile(session, sqlite.dialect())
        assert "INSERT INTO crud_test_pair" in sql
        assert "ON CONFLICT (lang, title) DO NOTHING" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_current_mysql_statement_uses_insert_ignore(self, crud_models, make_mock_session, name):
        """Pins today's behaviour (TODO(bug) in upsert.py): INSERT IGNORE instead of a no-op ON DUPLICATE KEY."""
        session = make_mock_session(name)
        service = crud_models.PairService(session)

        rowcount = service.bulk_upsert_do_nothing(DATA, index_elements=KEYS)

        assert rowcount == 2
        assert "INSERT IGNORE" in _compile(session, mysql.dialect())

    @pytest.mark.xfail(strict=True, reason="TODO(bug): MySQL must use a no-op ON DUPLICATE KEY UPDATE, not IGNORE")
    def test_mysql_statement_is_noop_on_duplicate_key_update(self, crud_models, make_mock_session):
        session = make_mock_session("mysql")
        service = crud_models.PairService(session)

        service.bulk_upsert_do_nothing(DATA, index_elements=KEYS)

        sql = _compile(session, mysql.dialect())
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "IGNORE" not in sql

    def test_mysql_ignores_index_elements(self, crud_models, make_mock_session):
        session = make_mock_session("mysql")
        service = crud_models.PairService(session)

        service.bulk_upsert_do_nothing(DATA, index_elements=["does_not_matter"])

        assert _executed_stmt(session) is not None

    @pytest.mark.parametrize("name", ["postgresql", "mssql"])
    def test_unsupported_dialect(self, crud_models, make_mock_session, name):
        session = make_mock_session(name)
        service = crud_models.PairService(session)

        with pytest.raises(NotImplementedError, match=f"bulk_upsert_do_nothing does not support dialect '{name}'"):
            service.bulk_upsert_do_nothing(DATA, index_elements=KEYS)
        session.execute.assert_not_called()

    def test_multi_row_statement_contains_every_row(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)
        rows = [{"lang": "en", "title": f"T{i}", "views": i} for i in range(3)]

        service.bulk_upsert_do_nothing(rows, index_elements=KEYS)

        params = _executed_stmt(session).compile(dialect=sqlite.dialect()).params
        assert sorted(v for k, v in params.items() if k.startswith("title")) == ["T0", "T1", "T2"]

    def test_commit_is_issued_by_default(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        crud_models.PairService(session).bulk_upsert_do_nothing(DATA, index_elements=KEYS)
        session.commit.assert_called_once()

    def test_commit_can_be_disabled(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        crud_models.PairService(session).bulk_upsert_do_nothing(DATA, index_elements=KEYS, commit=False)
        session.commit.assert_not_called()

    @pytest.mark.xfail(strict=True, reason="TODO: index_elements is documented as optional but currently required")
    def test_sqlite_index_elements_is_optional(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        service.bulk_upsert_do_nothing(DATA, index_elements=None)

        assert "ON CONFLICT DO NOTHING" in _compile(session, sqlite.dialect())

    @pytest.mark.xfail(
        strict=True, reason="TODO: items with different keys must raise ValueError (use _prepare_upsert_rows)"
    )
    def test_items_with_different_keys_are_rejected(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("sqlite"))
        rows = [
            {"lang": "en", "title": "A", "views": 1},
            {"lang": "en", "title": "B"},
        ]

        with pytest.raises(ValueError, match="same keys"):
            service.bulk_upsert_do_nothing(rows, index_elements=KEYS)


class TestBulkUpsertDoNothingSQLite:
    def test_insert(self, pair_service):
        rowcount = pair_service.bulk_upsert_do_nothing(
            [{"lang": "en", "title": "A", "views": 1}, {"lang": "en", "title": "B", "views": 2}],
            index_elements=KEYS,
        )

        assert rowcount == 2
        assert pair_service.count() == 2

    def test_duplicate_keeps_original(self, pair_service):
        pair_service.bulk_upsert_do_nothing([{"lang": "en", "title": "A", "views": 100}], index_elements=KEYS)

        rowcount = pair_service.bulk_upsert_do_nothing(
            [{"lang": "en", "title": "A", "views": 999}],
            index_elements=KEYS,
        )
        pair_service.expire_all()

        assert rowcount == 0
        assert pair_service.count() == 1
        assert pair_service.get_by(lang="en", title="A").views == 100

    def test_mixed_new_and_duplicate_rows(self, pair_service):
        pair_service.bulk_upsert_do_nothing([{"lang": "en", "title": "B", "views": 1}], index_elements=KEYS)

        rowcount = pair_service.bulk_upsert_do_nothing(
            [
                {"lang": "en", "title": "B", "views": 50},
                {"lang": "en", "title": "C", "views": 2},
            ],
            index_elements=KEYS,
        )
        pair_service.expire_all()

        assert rowcount == 1
        assert pair_service.count() == 2
        assert pair_service.get_by(title="B").views == 1
        assert pair_service.get_by(title="C").views == 2

    def test_commit_false_leaves_transaction_open(self, pair_service, crud_session):
        pair_service.bulk_upsert_do_nothing(
            [{"lang": "en", "title": "A", "views": 1}],
            index_elements=KEYS,
            commit=False,
        )
        assert pair_service.count() == 1  # visible inside the open transaction

        crud_session.rollback()

        assert pair_service.count() == 0

    def test_commit_true_persists(self, pair_service, crud_session):
        pair_service.bulk_upsert_do_nothing([{"lang": "en", "title": "A", "views": 1}], index_elements=KEYS)

        crud_session.rollback()  # nothing to roll back: the row was committed

        assert pair_service.count() == 1

    def test_constraint_error_is_logged_rolled_back_and_raised(self, pair_service, caplog):
        """views is NOT NULL: a NOT NULL violation is not a key conflict, so it must surface."""
        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                pair_service.bulk_upsert_do_nothing(
                    [{"lang": "en", "title": "A", "views": None}],
                    index_elements=KEYS,
                )

        assert "Error upserting Pair" in caplog.text
        assert pair_service.count() == 0  # the session is usable again


# ---------------------------------------------------------------------------
# bulk_upsert_do_update
# ---------------------------------------------------------------------------


class TestBulkUpsertDoUpdateStatements:
    def test_empty_items_is_noop_without_touching_session(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        assert service.bulk_upsert_do_update([], index_elements=KEYS, update_columns=["views"]) == 0
        session.execute.assert_not_called()

    def test_empty_items_wins_over_unsupported_dialect(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("postgresql"))
        assert service.bulk_upsert_do_update([], update_columns=["views"]) == 0

    @pytest.mark.parametrize("name", ["postgresql", "mssql"])
    def test_unsupported_dialect(self, crud_models, make_mock_session, name):
        session = make_mock_session(name)
        service = crud_models.PairService(session)

        with pytest.raises(NotImplementedError, match=f"bulk_upsert_do_update does not support dialect '{name}'"):
            service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["views"])
        session.execute.assert_not_called()

    @pytest.mark.parametrize("index_elements", [None, []])
    def test_sqlite_requires_index_elements(self, crud_models, make_mock_session, index_elements):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        with pytest.raises(ValueError, match="requires index_elements"):
            service.bulk_upsert_do_update(DATA, index_elements=index_elements, update_columns=["views"])
        session.execute.assert_not_called()

    def test_sqlite_statement(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        rowcount = service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["views"])

        assert rowcount == 2
        sql = _compile(session, sqlite.dialect())
        assert "ON CONFLICT (lang, title) DO UPDATE SET views = excluded.views" in sql

    def test_sqlite_multiple_update_columns(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)
        rows = [{"lang": "en", "title": "A", "views": 1, "note": "n"}]

        service.bulk_upsert_do_update(rows, index_elements=KEYS, update_columns=["views", "note"])

        sql = _compile(session, sqlite.dialect())
        assert "views = excluded.views" in sql
        assert "note = excluded.note" in sql

    @pytest.mark.parametrize("name", ["mysql", "mariadb"])
    def test_mysql_statement(self, crud_models, make_mock_session, name):
        session = make_mock_session(name)
        service = crud_models.PairService(session)

        rowcount = service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["views"])

        assert rowcount == 2
        sql = _compile(session, mysql.dialect())
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "views" in sql.split("ON DUPLICATE KEY UPDATE")[1]

    def test_mysql_multiple_update_columns(self, crud_models, make_mock_session):
        session = make_mock_session("mysql")
        service = crud_models.PairService(session)
        rows = [{"lang": "en", "title": "A", "views": 1, "note": "n"}]

        service.bulk_upsert_do_update(rows, update_columns=["views", "note"])

        update_clause = _compile(session, mysql.dialect()).split("ON DUPLICATE KEY UPDATE")[1]
        assert "views" in update_clause
        assert "note" in update_clause

    def test_mysql_does_not_need_index_elements(self, crud_models, make_mock_session):
        session = make_mock_session("mysql")
        service = crud_models.PairService(session)

        service.bulk_upsert_do_update(DATA, index_elements=None, update_columns=["views"])

        assert "ON DUPLICATE KEY UPDATE" in _compile(session, mysql.dialect())

    @pytest.mark.parametrize("dialect_name", ["sqlite", "mysql"])
    def test_commit_flag(self, crud_models, make_mock_session, dialect_name):
        session = make_mock_session(dialect_name)
        service = crud_models.PairService(session)

        service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["views"])
        session.commit.assert_called_once()

        session.commit.reset_mock()
        service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["views"], commit=False)
        session.commit.assert_not_called()

    @pytest.mark.xfail(strict=True, reason="TODO(bug): update_columns=None must default to non-key columns")
    def test_update_columns_default_to_non_key_columns(self, crud_models, make_mock_session):
        session = make_mock_session("sqlite")
        service = crud_models.PairService(session)

        service.bulk_upsert_do_update(DATA, index_elements=KEYS)

        sql = _compile(session, sqlite.dialect())
        assert "DO UPDATE SET views = excluded.views" in sql

    @pytest.mark.xfail(strict=True, reason="TODO: nothing to update must raise ValueError")
    def test_nothing_to_update_is_rejected(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("sqlite"))
        rows = [{"lang": "en", "title": "A"}]  # only key columns

        with pytest.raises(ValueError, match="nothing to update"):
            service.bulk_upsert_do_update(rows, index_elements=KEYS)

    @pytest.mark.xfail(strict=True, reason="TODO: unknown update column must raise ValueError (use _resolve_columns)")
    def test_unknown_update_column_is_rejected(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("sqlite"))

        with pytest.raises(ValueError, match="has no column attribute"):
            service.bulk_upsert_do_update(DATA, index_elements=KEYS, update_columns=["does_not_exist"])

    @pytest.mark.xfail(
        strict=True, reason="TODO: items with different keys must raise ValueError (use _prepare_upsert_rows)"
    )
    def test_items_with_different_keys_are_rejected(self, crud_models, make_mock_session):
        service = crud_models.PairService(make_mock_session("sqlite"))
        rows = [
            {"lang": "en", "title": "A", "views": 1},
            {"lang": "en", "title": "B"},
        ]

        with pytest.raises(ValueError, match="same keys"):
            service.bulk_upsert_do_update(rows, index_elements=KEYS, update_columns=["views"])


class TestBulkUpsertDoUpdateSQLite:
    def test_insert(self, pair_service):
        rowcount = pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 1}, {"lang": "en", "title": "B", "views": 2}],
            index_elements=KEYS,
            update_columns=["views"],
        )

        assert rowcount == 2
        assert pair_service.count() == 2

    def test_conflict_updates_value(self, pair_service):
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 100}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 200}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.expire_all()

        assert pair_service.count() == 1
        assert pair_service.get_by(lang="en", title="A").views == 200

    def test_only_listed_columns_are_overwritten(self, pair_service):
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 1, "note": "original"}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 2, "note": "changed"}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.expire_all()

        row = pair_service.get_by(lang="en", title="A")
        assert (row.views, row.note) == (2, "original")

    def test_multiple_update_columns(self, pair_service):
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 1, "note": "old"}],
            index_elements=KEYS,
            update_columns=["views", "note"],
        )
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 5, "note": "new"}],
            index_elements=KEYS,
            update_columns=["views", "note"],
        )
        pair_service.expire_all()

        row = pair_service.get_by(lang="en", title="A")
        assert (row.views, row.note) == (5, "new")

    def test_mixed_inserts_and_updates_in_one_batch(self, pair_service):
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 1}],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.bulk_upsert_do_update(
            [
                {"lang": "en", "title": "A", "views": 10},
                {"lang": "en", "title": "B", "views": 20},
            ],
            index_elements=KEYS,
            update_columns=["views"],
        )
        pair_service.expire_all()

        assert pair_service.count() == 2
        assert pair_service.get_by(title="A").views == 10
        assert pair_service.get_by(title="B").views == 20

    def test_commit_false_leaves_transaction_open(self, pair_service, crud_session):
        pair_service.bulk_upsert_do_update(
            [{"lang": "en", "title": "A", "views": 1}],
            index_elements=KEYS,
            update_columns=["views"],
            commit=False,
        )
        assert pair_service.count() == 1

        crud_session.rollback()

        assert pair_service.count() == 0

    def test_constraint_error_is_logged_rolled_back_and_raised(self, pair_service, caplog):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(IntegrityError):
                pair_service.bulk_upsert_do_update(
                    [{"lang": "en", "title": "A", "views": None}],
                    index_elements=KEYS,
                    update_columns=["views"],
                )

        assert "Error upserting Pair" in caplog.text
        assert pair_service.count() == 0


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


class TestPrepareUpsertRows:
    def test_empty_input(self, pair_service):
        assert pair_service._prepare_upsert_rows([]) == []

    def test_rows_are_copied(self, pair_service):
        original = [{"lang": "en", "title": "A", "views": 1}]

        rows = pair_service._prepare_upsert_rows(original)
        rows[0]["views"] = 999

        assert rows is not original
        assert original[0]["views"] == 1

    def test_accepts_any_iterable(self, pair_service):
        gen = ({"lang": "en", "title": str(i), "views": i} for i in range(3))

        rows = pair_service._prepare_upsert_rows(gen)

        assert [row["title"] for row in rows] == ["0", "1", "2"]

    def test_key_order_does_not_matter(self, pair_service):
        rows = pair_service._prepare_upsert_rows(
            [
                {"lang": "en", "title": "A", "views": 1},
                {"views": 2, "title": "B", "lang": "en"},
            ]
        )
        assert len(rows) == 2

    def test_single_row_is_always_consistent(self, pair_service):
        assert pair_service._prepare_upsert_rows([{"a": 1}]) == [{"a": 1}]

    def test_different_keys_rejected(self, pair_service):
        with pytest.raises(ValueError, match="all items must have the same keys") as excinfo:
            pair_service._prepare_upsert_rows([{"a": 1, "b": 2}, {"a": 1}])

        message = str(excinfo.value)
        assert "['a', 'b']" in message  # expected keys
        assert "['a']" in message  # offending row


class TestResolveColumns:
    @pytest.mark.parametrize("names", [None, []])
    def test_nothing_to_resolve(self, pair_service, names):
        assert pair_service._resolve_columns(names) == []

    def test_resolves_in_given_order(self, pair_service):
        columns = pair_service._resolve_columns(["views", "lang"])
        assert [column.name for column in columns] == ["views", "lang"]

    def test_attribute_names_are_mapped_to_columns(self, renamed_service):
        columns = renamed_service._resolve_columns(["label", "pk_attr"])
        assert [column.name for column in columns] == ["name", "id"]

    def test_column_names_that_are_not_attribute_names_are_rejected(self, renamed_service):
        with pytest.raises(ValueError, match="has no column attribute 'name'"):
            renamed_service._resolve_columns(["name"])

    def test_unknown_name_raises_clear_error(self, pair_service):
        with pytest.raises(ValueError, match="Pair has no column attribute 'nope'") as excinfo:
            pair_service._resolve_columns(["views", "nope"])

        # raised "from None": the KeyError must not leak into the traceback
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True


class TestExecuteUpsert:
    def test_returns_rowcount_and_commits(self, crud_models, make_mock_session):
        session = make_mock_session(rowcount=7)
        service = crud_models.PairService(session)
        stmt = object()

        assert service._execute_upsert(stmt, commit=True) == 7

        session.execute.assert_called_once_with(stmt)
        session.commit.assert_called_once()

    def test_commit_false_skips_commit(self, crud_models, make_mock_session):
        session = make_mock_session(rowcount=3)
        service = crud_models.PairService(session)

        assert service._execute_upsert(object(), commit=False) == 3
        session.commit.assert_not_called()

    def test_execute_failure_rolls_back_logs_and_reraises(self, crud_models, make_mock_session, caplog):
        session = make_mock_session()
        session.execute.side_effect = RuntimeError("boom")
        service = crud_models.PairService(session)

        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError, match="boom"):
                service._execute_upsert(object(), commit=True)

        session.rollback.assert_called_once()
        session.commit.assert_not_called()
        assert "Error upserting Pair: boom" in caplog.text

    def test_failing_rollback_does_not_mask_the_original_error(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.execute.side_effect = RuntimeError("boom")
        session.rollback.side_effect = RuntimeError("rollback failed")
        service = crud_models.PairService(session)

        with pytest.raises(RuntimeError, match="boom"):
            service._execute_upsert(object(), commit=True)

    def test_commit_failure_rolls_back_and_reraises(self, crud_models, make_mock_session):
        session = make_mock_session()
        session.commit.side_effect = RuntimeError("commit failed")
        service = crud_models.PairService(session)

        with pytest.raises(RuntimeError, match="commit failed"):
            service._execute_upsert(object(), commit=True)

        session.rollback.assert_called()
