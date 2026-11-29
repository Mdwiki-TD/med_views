"""
Structure tests for the crud_service package: guards the split into
CRUDServiceHelper -> CRUDUpsertService -> CRUDService so that methods stay
where they belong and remain reachable directly from CRUDService.
"""

from __future__ import annotations

import pytest

import src.app.database.views_db.crud_service as pkg
from src.app.database.views_db.crud_service import (
    CRUDService,
    CRUDServiceHelper,
    CRUDUpsertService,
)
from src.app.database.views_db.crud_service import helper as helper_mod
from src.app.database.views_db.crud_service import service as service_mod
from src.app.database.views_db.crud_service import upsert as upsert_mod

HELPER_MEMBERS = [
    "validate_or_raise",
    "dialect_name",
    "_is_sqlite",
    "_is_mysql",
    "_year_sql",
]

UPSERT_MEMBERS = [
    "upsert_by",
    "bulk_upsert_do_nothing",
    "bulk_upsert_do_update",
    "_prepare_upsert_rows",
    "_resolve_columns",
    "_execute_upsert",
]

SERVICE_MEMBERS = [
    "get",
    "get_record_by_id",
    "get_by",
    "list_all",
    # "list",
    "list_by_statement",
    "count",
    "exists",
    "add_record",
    "create",
    "update",
    "update_by_id",
    "upsert",
    "delete",
    "delete_record",
    "delete_by",
    "bulk_create",
    "bulk_update",
    "get_or_404",
    "update_or_404",
    "commit_or_rollback",
    "_base_select",
    "expire_all",
    "_release_db_connection",
]


class TestPackageExports:
    def test_package_all(self):
        assert sorted(pkg.__all__) == ["CRUDService", "CRUDServiceHelper", "CRUDUpsertService"]

    def test_classes_come_from_their_modules(self):
        assert CRUDServiceHelper is helper_mod.CRUDServiceHelper
        assert CRUDUpsertService is upsert_mod.CRUDUpsertService
        assert CRUDService is service_mod.CRUDService

    def test_module_all(self):
        assert service_mod.__all__ == ["CRUDService"]


class TestInheritance:
    def test_layer_order(self):
        mro = CRUDService.__mro__
        assert mro.index(CRUDService) < mro.index(CRUDUpsertService) < mro.index(CRUDServiceHelper)

    def test_subclass_relationships(self):
        assert issubclass(CRUDService, CRUDUpsertService)
        assert issubclass(CRUDUpsertService, CRUDServiceHelper)
        assert not issubclass(CRUDServiceHelper, CRUDUpsertService)


class TestMethodPlacement:
    @pytest.mark.parametrize("name", HELPER_MEMBERS)
    def test_helper_members_are_defined_on_helper(self, name):
        assert name in CRUDServiceHelper.__dict__
        assert name not in CRUDUpsertService.__dict__
        assert name not in CRUDService.__dict__
        # ...and still reachable directly from CRUDService.
        assert getattr(CRUDService, name) is getattr(CRUDServiceHelper, name)

    @pytest.mark.parametrize("name", UPSERT_MEMBERS)
    def test_upsert_members_are_defined_on_upsert_mixin(self, name):
        assert name in CRUDUpsertService.__dict__
        assert name not in CRUDServiceHelper.__dict__
        assert name not in CRUDService.__dict__
        assert getattr(CRUDService, name) is getattr(CRUDUpsertService, name)

    @pytest.mark.parametrize("name", SERVICE_MEMBERS)
    def test_service_members_are_defined_on_service(self, name):
        assert name in CRUDService.__dict__
        assert name not in CRUDUpsertService.__dict__
        assert name not in CRUDServiceHelper.__dict__

    @pytest.mark.parametrize("name", ["get_by", "create", "update"])
    def test_type_checking_stubs_do_not_exist_at_runtime(self, name):
        # The mixin declares these only under TYPE_CHECKING; if they leaked into the
        # runtime class they could shadow the real implementations in other MROs.
        assert not hasattr(CRUDUpsertService, name)
        assert not hasattr(CRUDServiceHelper, name)

    def test_helper_has_no_crud_or_upsert_methods(self):
        for name in SERVICE_MEMBERS + UPSERT_MEMBERS:
            assert not hasattr(CRUDServiceHelper, name), name

    def test_upsert_mixin_has_no_crud_methods(self):
        for name in SERVICE_MEMBERS:
            assert not hasattr(CRUDUpsertService, name), name


class TestSubclassing:
    def test_subclass_can_override_a_mixin_method(self):
        class Custom(CRUDService):
            model = object

            def _is_mysql(self) -> bool:  # overrides the helper implementation
                return True

        assert Custom(session=object())._is_mysql() is True
        assert CRUDServiceHelper._is_mysql is not Custom._is_mysql
