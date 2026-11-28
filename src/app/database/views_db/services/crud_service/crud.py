"""
Generic CRUD service/repository for Flask-SQLAlchemy models.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import Any, TypeVar

from sqlalchemy import Select, delete, func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ....exceptions import RecordNotFoundError
from ...models.base import BaseModel
from .crud_upsert import CRUDUpsertService
from .crud_helper import CRUDServiceHelper

logger = logging.getLogger(__name__)

PKT = TypeVar("PKT")  # primary key type, e.g. int, str, uuid.UUID


class CRUDService[ModelT: BaseModel](CRUDUpsertService, CRUDServiceHelper):
    """
    Generic CRUD service wrapping a single SQLAlchemy model.

    The model class is resolved automatically from the generic argument
    of the subclass, e.g. ``class AdminService(CRUDService[AdminUserRecord, int])``.
    """

    model: type[ModelT]

    def __init__(self, session: Session | Any) -> None:
        self.session = session

        if getattr(self, "model", None) is None:
            raise ValueError("CRUDService requires a model class")

        self.model_name = getattr(self.model, "__name__", None)

        super().__init__(
            session,
            self.dialect_name,
        )

    # ------------------------------------------------------------------ #
    # Read
    # ------------------------------------------------------------------ #

    def get(self, pk: PKT) -> ModelT | None:  # pyright: ignore[reportInvalidTypeVarUse]
        return self.get_record_by_id(pk)

    def get_record_by_id(self, pk: PKT) -> ModelT | None:  # pyright: ignore[reportInvalidTypeVarUse]
        """Fetch a single row by primary key, or None if it doesn't exist.

        Raises database connection errors to the caller; only returns None
        when the row genuinely does not exist.
        """
        return self.session.get(self.model, pk)

    def get_by(self, **filters: Any) -> ModelT | None:
        """Fetch a single row matching the given column=value filters.

        Raises database connection errors to the caller; only returns None
        when no matching row is found.
        """
        stmt = self._base_select().filter_by(**filters)
        return self.session.execute(stmt).scalars().first()  # pyright: ignore[reportReturnType]

    def list_all(
        self,
        order_by: Iterable[Any] | None = None,
    ) -> list[ModelT]:
        try:
            stmt = self.session.query(self.model)

            if order_by:
                stmt = stmt.order_by(*order_by)

            return list(stmt.all())
        except Exception as exc:
            logger.error("Error listing %s records: %s", self.model_name, exc)
            return []

    def list(
        self,
        *,
        filters: dict[str, Any] | None = None,
        order_by: Iterable[Any] | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[ModelT]:
        """
        Fetch multiple rows.

        `filters` is a simple column=value equality mapping. For anything
        more complex (OR, LIKE, joins, etc.), build your own `Select` and
        pass it to `list_by_statement` instead.
        """
        try:
            stmt = self._base_select()
            if filters:
                stmt = stmt.filter_by(**filters)
            if order_by:
                stmt = stmt.order_by(*order_by)
            if limit is not None:
                stmt = stmt.limit(limit)
            if offset is not None:
                stmt = stmt.offset(offset)
            result = self.session.execute(stmt).scalars().all()
            return list(result)  # pyright: ignore[reportReturnType]
        except Exception as exc:
            logger.error("Error listing %s records: %s", self.model_name, exc)
            return []

    def list_by_statement(self, stmt: Select[tuple[ModelT]]) -> Sequence[ModelT]:
        """Escape hatch: run a caller-built Select and return scalar results."""
        return self.session.execute(stmt).scalars().all()  # pyright: ignore[reportReturnType]

    def count(self, filters: dict[str, Any] | None = None) -> int:
        stmt = select(func.count()).select_from(self.model)
        if filters:
            stmt = stmt.filter_by(**filters)
        return self.session.execute(stmt).scalar_one()

    def exists(self, **filters: Any) -> bool:
        stmt = select(self._base_select().filter_by(**filters).exists())
        return bool(self.session.execute(stmt).scalar())

    # ------------------------------------------------------------------ #
    # Write
    # ------------------------------------------------------------------ #

    def add_record(self, instance: ModelT) -> ModelT:
        """Instantiate the model with `fields` and persist it."""
        try:
            self.session.add(instance)
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

        try:
            self.commit_or_rollback()
            self.session.refresh(instance)
            return instance
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

    def create(self, **fields: Any) -> ModelT:
        """Instantiate the model with `fields` and persist it."""
        try:
            instance = self.model(**fields)
            self.session.add(instance)
        except Exception:
            logger.error("Error adding %s", self.model_name)
            raise

        try:
            self.commit_or_rollback()
            self.session.refresh(instance)
            return instance

        except (IntegrityError, Exception):
            logger.error("Error adding %s", self.model_name)
            raise

    def update(self, instance: ModelT, **fields: Any) -> ModelT:
        """Set attributes on `instance` and persist the change."""
        for key, value in fields.items():
            if not hasattr(instance, key):
                logger.warning("%s has no attribute %r; ignoring", self.model_name, key)
                # raise CRUDError(f"{self.model_name} has no attribute '{key}'")
                continue
            if value is not None:
                setattr(instance, key, value)

        self.commit_or_rollback()
        self.session.refresh(instance)

        return instance

    def update_by_id(
        self,
        pk: PKT,  # pyright: ignore[reportInvalidTypeVarUse]
        data: dict[str, Any],
        validate: bool = False,
    ) -> ModelT:
        """Set attributes on `instance` and persist the change."""
        record = self.get_record_by_id(pk)
        if record is None:
            logger.error("Error updating %s id=%s: record not found", self.model_name, pk)
            raise RecordNotFoundError(f"{self.model_name} with id={pk!r} not found")

        try:
            # if validate and hasattr(record, "validate"): record.validate()
            self.update(record, **data)
            return record
        except Exception as exc:
            logger.error("Error updating %s id=%s: %s", self.model_name, pk, exc)
            raise

    def upsert(self, pk: PKT, **fields: Any) -> tuple[ModelT, bool]:  # pyright: ignore[reportInvalidTypeVarUse]
        """
        Update the row with primary key `pk` if it exists, else create it.
        Returns (instance, created).
        """
        instance = self.get_record_by_id(pk)
        if instance is not None:
            return self.update(instance, **fields), False
        return self.create(**fields), True

    def delete(self, pk: PKT) -> bool:  # pyright: ignore[reportInvalidTypeVarUse]
        """Delete a record by primary key.

        Args:
            pk: Primary key value for the configured model.

        Returns:
            True when a row was deleted, otherwise False.
        """
        if pk is None:
            return False

        record = self.get_record_by_id(pk)
        if record:
            return self.delete_record(record)
        return False

    def delete_record(self, record: ModelT) -> bool:
        try:
            self.session.delete(record)
            self.commit_or_rollback()
            return True
        except Exception as e:
            logger.error("Error deleting %s %s", self.model_name, e)
            return False

    # ------------------------------------------------------------------ #
    # bulk insert / upsert / delete
    # ------------------------------------------------------------------ #

    def delete_by(self, **filters: Any) -> int:
        """Delete all rows matching the given column=value filters.

        Returns:
            int: Number of rows deleted.
        """
        stmt = delete(self.model).filter_by(**filters)
        result = self.session.execute(stmt)
        return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]

    def bulk_create(self, items: Iterable[dict[str, Any]]) -> Sequence[ModelT]:
        try:
            instances = [self.model(**fields) for fields in items]
            self.session.add_all(instances)
            self.commit_or_rollback()
        except Exception as exc:
            logger.error("Error bulk creating %s: %s", self.model_name, exc)
            # Rollback to clear any invalid transaction state so the session
            # can recover on the next call.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise
        return instances

    def bulk_update(self, items: Iterable[dict[str, Any]], *, commit: bool = True) -> int:
        """Update many rows by primary key in a single executemany call.

        Each item must contain the primary key attribute(s) of the model plus the
        columns to change, e.g. ``[{"id": 1, "status": "done"}, {"id": 2, "status": "failed"}]``.
        Items may update different columns; they are grouped by SQLAlchemy.

        Args:
            items: Mappings of primary key + new values.
            commit: Commit after the update. Pass False to let the caller control the transaction.

        Returns:
            The number of items submitted for update.

        Raises:
            ValueError: If an item is missing a primary key attribute or has nothing to update.
        """
        rows = list(items)
        if not rows:
            return 0

        mapper = inspect(self.model)
        pk_names = [
            mapper.get_property_by_column(col).key for col in mapper.primary_key
        ]  # pyright: ignore[reportOptionalMemberAccess]

        for row in rows:
            missing = [name for name in pk_names if name not in row]
            if missing:
                raise ValueError(f"bulk_update: item is missing primary key field(s) {missing}: {row}")

            if len(row) == len(pk_names):
                raise ValueError(f"bulk_update: item has no fields to update: {row}")

        try:
            # ORM bulk UPDATE by primary key (SQLAlchemy 2.0)
            self.session.execute(update(self.model), rows)
            if commit:
                self.commit_or_rollback()
        except Exception as exc:
            logger.error("Error bulk updating %s: %s", self.model_name, exc)
            # Rollback to clear any invalid transaction state (e.g. after a
            # lost connection) so the session can recover on the next call.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise

        return len(rows)

    # ------------------------------------------------------------------ #
    # or 404
    # ------------------------------------------------------------------ #

    def get_or_404(self, pk: PKT, description: str | None = None) -> ModelT:  # pyright: ignore[reportInvalidTypeVarUse]
        """Fetch a single row by primary key, or raise a 404."""
        instance = self.get_record_by_id(pk)
        if instance is None:
            raise RecordNotFoundError(description or f"{self.model_name} with id={pk!r} not found")

        return instance

    def update_or_404(self, pk: PKT, **kwargs) -> ModelT:  # pyright: ignore[reportInvalidTypeVarUse]
        """Update an assessment record."""
        orm_obj = self.get_record_by_id(pk)
        if not orm_obj:
            raise RecordNotFoundError(f"Record with ID {pk} not found")

        if not kwargs:
            return orm_obj

        return self.update(orm_obj, **kwargs)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def _base_select(self) -> Select[tuple[ModelT]]:
        return select(self.model)  # pyright: ignore[reportReturnType]

    def commit_or_rollback(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def expire_all(self) -> None:
        self.session.expire_all()

    @staticmethod
    def validate_or_raise(_match_empty: bool = True, **kwargs) -> None:
        CRUDServiceHelper.validate_or_raise(_match_empty, **kwargs)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def dialect_name(self):
        return self.session.get_bind().dialect.name

    def _release_db_connection(self) -> None:
        """End the read transaction left open by the initial loads.

        The loads above leave the session in a transaction that keeps its connection
        checked out. Fetching the first changed title can take minutes, during which
        that connection sits idle and the server drops it ("MySQL server has gone away").
        ``pool_pre_ping`` / ``pool_recycle`` only apply when a connection is taken from the
        pool, so they cannot help a connection that never went back. Committing returns it,
        and the next ``persist`` checks out a fresh, validated one.
        """
        try:
            self.commit_or_rollback()
        except Exception as e:
            logger.warning("Failed to release DB connection: %s", e)


__all__ = [
    "CRUDService",
]
