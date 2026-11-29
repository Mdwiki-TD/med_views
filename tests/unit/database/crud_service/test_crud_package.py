"""
Structure tests for the crud_service package: public exports, class hierarchy
and where each method lives after the split.
"""

from __future__ import annotations

import pytest

import src.app.database.views_db.crud_service as package
from src.app.database.views_db.crud_service import (
    CRUDService,
    CRUDServiceHelper,
    CRUDUpsertService,
)
from src.app.database.views_db.crud_service import helper as helper_module
from src.app.database.views_db.crud_service import service as service_module
from src.app.database.views_db.crud_service import upsert as upsert_module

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
    "get_record_by_id",
    "get_by",
    "list_all",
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


class TestPublicApi:
    def test_package_exports(self):
        assert sorted(package.__all__) == ["CRUDService", "CRUDServiceHelper", "CRUDUpsertService"]

    def test_exports_are_the_module_classes(self):
        assert package.CRUDService is service_module.CRUDService
        assert package.CRUDUpsertService is upsert_module.CRUDUpsertService
        assert package.CRUDServiceHelper is helper_module.CRUDServiceHelper

    def test_service_module_exports_only_crud_service(self):
        assert service_module.__all__ == ["CRUDService"]

    def test_crud_service_is_subscriptable(self, crud_models):
        alias = CRUDService[crud_models.Widget]
        assert alias.__origin__ is CRUDService


class TestHierarchy:
    def test_inheritance_chain(self):
        assert issubclass(CRUDService, CRUDUpsertService)
        assert issubclass(CRUDUpsertService, CRUDServiceHelper)
        assert not issubclass(CRUDServiceHelper, CRUDUpsertService)
        assert not issubclass(CRUDUpsertService, CRUDService)

    def test_method_resolution_order(self):
        mro = CRUDService.__mro__
        assert mro.index(CRUDService) < mro.index(CRUDUpsertService) < mro.index(CRUDServiceHelper)

    def test_services_are_instances_of_every_layer(self, widget_service):
        assert isinstance(widget_service, CRUDUpsertService)
        assert isinstance(widget_service, CRUDServiceHelper)


class TestMembersLiveInTheRightLayer:
    @pytest.mark.parametrize("name", HELPER_MEMBERS)
    def test_helper_members(self, name):
        assert name in vars(CRUDServiceHelper)
        assert name not in vars(CRUDUpsertService)
        assert name not in vars(CRUDService)

    @pytest.mark.parametrize("name", UPSERT_MEMBERS)
    def test_upsert_members(self, name):
        assert name in vars(CRUDUpsertService)
        assert name not in vars(CRUDServiceHelper)
        assert name not in vars(CRUDService)

    @pytest.mark.parametrize("name", SERVICE_MEMBERS)
    def test_service_members(self, name):
        assert name in vars(CRUDService)
        assert name not in vars(CRUDServiceHelper)
        assert name not in vars(CRUDUpsertService)

    @pytest.mark.parametrize("name", HELPER_MEMBERS + UPSERT_MEMBERS + SERVICE_MEMBERS)
    def test_everything_is_reachable_from_crud_service(self, name):
        assert hasattr(CRUDService, name)

    def test_validate_or_raise_is_a_static_method(self):
        assert isinstance(vars(CRUDServiceHelper)["validate_or_raise"], staticmethod)

    def test_dialect_name_is_a_property(self):
        assert isinstance(vars(CRUDServiceHelper)["dialect_name"], property)

    def test_type_checking_stubs_do_not_exist_at_runtime(self):
        """upsert.py declares get_by/create/update only under TYPE_CHECKING; they must not shadow CRUDService."""
        for name in ("get_by", "create", "update"):
            assert name not in vars(CRUDUpsertService)
            assert getattr(CRUDService, name) is vars(CRUDService)[name]
