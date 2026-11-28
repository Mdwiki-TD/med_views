"""
Generic CRUD service/repository for Flask-SQLAlchemy models.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import Any, TypeVar

from sqlalchemy import Select, delete, func, inspect, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...exceptions import RecordNotFoundError
from ..models.base import BaseModel

logger = logging.getLogger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)
PKT = TypeVar("PKT")  # primary key type, e.g. int, str, uuid.UUID


class CRUDService[ModelT]:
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

    def upsert_by(self, keys: dict[str, Any], **fields: Any) -> tuple[ModelT, bool]:
        """
        Update the row matching `keys` if it exists, else create it.

        `keys` defines the *lookup identity* — the columns used to determine whether a matching row already exists
        (e.g. email or external_id). `fields` are the remaining values to update/create with.

        Important notes:
        - `keys` must not be empty. An empty dict would make get_by() run with no filters at all, potentially
          returning an arbitrary first row from the table.
        - `keys` and `fields` must not overlap on column names. This guarantees the "lookup identity" and "created
          identity" are always the same. Without this check, the lookup could search using one value (e.g. an old
          email) while the newly created row ends up with a different value (e.g. a new email) for that same column.
        - There is a potential race condition between the lookup step (get_by) and the insert step (create): two
          concurrent calls could both see "no row exists" and both attempt to create one, causing one of them to
          fail with a unique-constraint IntegrityError. We catch that and retry as an update instead of failing
          outright.
        - This approach relies on an actual unique constraint in the database on the `keys` columns. Without one,
          IntegrityError will never be raised, and nothing will actually prevent duplicate concurrent inserts.

        Args:
            keys: Lookup identity columns; must not be empty.
            **fields: Remaining fields to update on an existing row, or to add (merged with keys) when creating a
                new one.

        Returns:
            tuple: (instance, created) where created=True if a new row was created, or False if an existing row was
            updated.

        Raises:
            ValueError: If `keys` is empty, or if `keys` and `fields` overlap.
            IntegrityError: If creation fails for a reason other than the expected key race (e.g. a different
                unique constraint), and the retry lookup also fails to find the row.
        """
        # 1) Reject empty keys: without this, get_by() would search with no filters at all, potentially returning
        #    an arbitrary first row from the table instead of a real match.
        if not keys:
            raise ValueError("upsert_by requires at least one non-empty key")

        # 2) Reject overlapping column names between keys and fields, to prevent the lookup identity from
        #    diverging from the created identity (see the "Important notes" section in the docstring above).
        overlap = set(keys) & set(fields)
        if overlap:
            raise ValueError(f"upsert_by: keys and fields overlap: {overlap}")

        # 3) Try to find an existing row using keys only. `fields` is intentionally excluded from the lookup so
        #    that the search identity can never be influenced by the values we intend to write.
        instance = self.get_by(**keys)
        if instance is not None:
            # Row exists -> update fields only (keys are left untouched, since they define identity).
            return self.update(instance, **fields), False

        # 4) No matching row found (as far as we could see) -> attempt to create one. `keys` is merged with
        #    `fields` so the new row's identity columns are populated alongside the rest of its data.
        data = {**keys, **fields}
        try:
            return self.create(**data), True
        except IntegrityError:
            # Most likely a race: a concurrent request created the same row between our get_by() call above and
            # this create() call. Roll back the failed transaction, then re-fetch and update instead of creating.
            self.session.rollback()
            instance = self.get_by(**keys)
            if instance is not None:
                return self.update(instance, **fields), False
            # The row still doesn't exist, so the error came from something else (e.g. a different unique
            # constraint on `fields`) -> re-raise the original error rather than masking it.
            raise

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
        pk_names = [mapper.get_property_by_column(col).key for col in mapper.primary_key]  # pyright: ignore[reportOptionalMemberAccess]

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
    # Dialect-aware bulk upsert (MySQL / SQLite)
    # ------------------------------------------------------------------ #

    def bulk_upsert_do_nothing(
        self,
        items: Iterable[dict[str, Any]],
        *,
        index_elements: Sequence[str] | None = None,
        commit: bool = True,
    ) -> int:
        """Insert many rows, silently skipping rows that hit a unique/primary key conflict.

        - SQLite: ``INSERT ... ON CONFLICT [(cols)] DO NOTHING``.
        - MySQL: ``INSERT ... ON DUPLICATE KEY UPDATE pk = pk`` (a no-op update). This is used
          instead of ``INSERT IGNORE`` because IGNORE also hides unrelated errors
          (data truncation, NOT NULL violations, ...).

        Args:
            items: Mappings of attribute name -> value. All items must have the same keys.
            index_elements: Optional conflict target (attribute names). Only used by SQLite;
                MySQL reacts to any unique key, so it ignores this argument.
            commit: Commit after the statement. Pass False to let the caller control the transaction.

        Returns:
            The affected row count reported by the driver. It is only reliable as "rows actually
            inserted" on SQLite; on MySQL a no-op update may report 0 or 1 depending on driver flags.

        Raises:
            ValueError: If items have different keys or a column name is unknown.
            NotImplementedError: If the active dialect is not MySQL/MariaDB or SQLite.
        """
        rows = self._prepare_upsert_rows(items)
        if not rows:
            return 0

        if self._is_sqlite():
            # SQLite
            index_elements = self._resolve_columns(index_elements) if index_elements else None
            stmt = sqlite_insert(self.model).on_conflict_do_nothing(index_elements=index_elements)
        elif self._is_mysql():
            # Self-assignment of the primary key: the row is left untouched on duplicates.
            # The real column is used (not VALUES(pk)), otherwise a conflict on another unique
            # key would overwrite the primary key of the existing row.
            pk_col = inspect(self.model).primary_key[0]
            stmt = mysql_insert(self.model).on_duplicate_key_update({pk_col.name: pk_col})
        else:
            raise NotImplementedError(f"bulk_upsert_do_nothing does not support dialect {self.dialect_name!r}")

        return self._execute_upsert(stmt, rows, commit=commit)

    def bulk_upsert_do_update(
        self,
        items: Iterable[dict[str, Any]],
        *,
        index_elements: Sequence[str] | None = None,
        update_columns: Sequence[str] | None = None,
        commit: bool = True,
    ) -> int:
        """Insert many rows; on a unique/primary key conflict update the existing row instead.

        - SQLite: ``INSERT ... ON CONFLICT (cols) DO UPDATE SET col = excluded.col``.
        - MySQL: ``INSERT ... ON DUPLICATE KEY UPDATE col = VALUES(col)``.

        Args:
            items: Mappings of attribute name -> value. All items must have the same keys.
            index_elements: Conflict target (attribute names). REQUIRED on SQLite (it needs an
                explicit target for DO UPDATE). Ignored on MySQL, which reacts to any unique key.
            update_columns: Attribute names to overwrite on conflict. Defaults to every key in the
                items except the primary key and ``index_elements``.
            commit: Commit after the statement. Pass False to let the caller control the transaction.

        Returns:
            The affected row count reported by the driver. On MySQL an updated row counts as 2 and
            an unchanged row as 0, so do not treat it as "number of items".

        Raises:
            ValueError: On inconsistent item keys, unknown columns, missing ``index_elements``
                (SQLite) or when there is nothing to update.
            NotImplementedError: If the active dialect is not MySQL/MariaDB or SQLite.
        """
        rows = self._prepare_upsert_rows(items)
        if not rows:
            return 0

        if self.dialect_name not in ("sqlite", "mysql", "mariadb"):
            raise NotImplementedError(f"bulk_upsert_do_update does not support dialect {self.dialect_name!r}")

        if self._is_sqlite() and not index_elements:
            raise ValueError("bulk_upsert_do_update on SQLite requires index_elements")

        if update_columns is None:
            mapper = inspect(self.model)
            skip = {mapper.get_property_by_column(col).key for col in mapper.primary_key}
            skip.update(index_elements or ())
            update_columns = [key for key in rows[0] if key not in skip]

        update_cols = self._resolve_columns(update_columns)
        if not update_cols:
            raise ValueError("bulk_upsert_do_update: no columns to update; use bulk_upsert_do_nothing instead")

        if self._is_mysql():
            stmt = mysql_insert(self.model)
            mysql_set = {col.name: stmt.inserted[col.name] for col in update_cols}
            stmt = stmt.on_duplicate_key_update(mysql_set)
        else:
            # SQLite: use stmt.excluded.<col> for the would-be-inserted value.
            stmt = sqlite_insert(self.model)
            sqlite_set = {col.name: stmt.excluded[col.name] for col in update_cols}
            stmt = stmt.on_conflict_do_update(
                index_elements=self._resolve_columns(index_elements),
                set_=sqlite_set,
            )

        return self._execute_upsert(stmt, rows, commit=commit)

    def _prepare_upsert_rows(self, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Copy the items and make sure they all share the same set of keys."""
        rows = [dict(item) for item in items]
        if not rows:
            return rows

        expected = set(rows[0])
        for row in rows[1:]:
            if set(row) != expected:
                raise ValueError(
                    f"upsert: all items must have the same keys; expected {sorted(expected)}, got {sorted(row)}"
                )
        return rows

    def _resolve_columns(self, names: Sequence[str] | None) -> list[Any]:
        """Map model attribute names to their Column objects."""
        mapper = inspect(self.model)
        columns = []
        for name in names or ():
            try:
                columns.append(mapper.columns[name])
            except KeyError:
                raise ValueError(f"{self.model_name} has no column attribute {name!r}") from None
        return columns

    def _execute_upsert(self, stmt: Any, rows: list[dict[str, Any]], *, commit: bool) -> int:
        try:
            result = self.session.execute(stmt, rows)
            if commit:
                self.commit_or_rollback()
        except Exception as exc:
            logger.error("Error upserting %s: %s", self.model_name, exc)
            # Roll back to clear any invalid transaction state so the session can recover.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise
        return result.all  # pyright: ignore[reportAttributeAccessIssue]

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

    def commit_or_rollback(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _base_select(self) -> Select[tuple[ModelT]]:
        return select(self.model)  # pyright: ignore[reportReturnType]

    def expire_all(self) -> None:
        self.session.expire_all()

    @staticmethod
    def validate_or_raise(_match_empty: bool = True, **kwargs) -> None:
        for x, v in kwargs.items():
            # (if not v) will catch (None, 0, [], {}, etc.)
            if (_match_empty and not v) or v is None:
                raise ValueError(f"{x.capitalize()} is required")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def dialect_name(self):
        return self.session.get_bind().dialect.name

    def _is_sqlite(self) -> bool:
        return self.dialect_name == "sqlite"

    def _is_mysql(self) -> bool:
        """Return True if the session is bound to a MySQL or MariaDB engine."""
        return self.dialect_name in ("mysql", "mariadb")

    def _year_sql(self, column: str) -> str:
        """
        Return a raw SQL fragment that extracts the year of ``column``.

        Raw SQL passed to ``text()`` cannot use ``YEAR()`` on SQLite, so the
        fragment is chosen according to the active engine.
        """
        if self._is_sqlite():
            return f"CAST(strftime('%Y', {column}) AS INTEGER)"
        return f"YEAR({column})"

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
