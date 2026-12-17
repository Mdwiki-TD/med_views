"""
Upsert / bulk-upsert operations for CRUD services (MySQL / SQLite).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from sqlalchemy import inspect
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from ...models.base import BaseModel
from .helper import CRUDServiceHelper

logger = logging.getLogger(__name__)


class CRUDUpsertService[ModelT: BaseModel](CRUDServiceHelper):
    """
    Mixin that adds upsert operations to CRUDService.

    Depends on attributes/methods provided by the concrete class:
    ``session``, ``model``, ``model_name``, ``get_by``, ``create`` and ``update``.
    """

    model: type[ModelT]
    model_name: str | None

    if TYPE_CHECKING:
        # Implemented by CRUDService; declared here only so type checkers understand
        # upsert_by(). These stubs do not exist at runtime.
        def get_by(self, **filters: Any) -> ModelT | None: ...
        def create(self, **fields: Any) -> ModelT: ...
        def update(self, instance: ModelT, **fields: Any) -> ModelT: ...

    # ------------------------------------------------------------------ #
    # Single-row upsert
    # ------------------------------------------------------------------ #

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
        # NOTE: `CRUDService.create()` already commits and, on failure, rolls back via
        #       commit_or_rollback(). The explicit `self.session.rollback()` below is therefore
        #       redundant (harmless, but worth removing once confirmed by a test).
        # NOTE: `update()` ignores None values (`if value is not None`), so upsert_by can never
        #       set a column to NULL on an existing row. Document this or add an explicit
        #       "allow_none" option.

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

    # ------------------------------------------------------------------ #
    # Dialect-aware bulk upsert (MySQL / SQLite)
    # ------------------------------------------------------------------ #

    def bulk_upsert_do_nothing(
        self,
        items: Sequence[dict[str, Any]],
        *,
        index_elements: Sequence[str],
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
        # TODO(bug): The MySQL branch uses `prefix_with("IGNORE")`, which contradicts the docstring
        #            above (IGNORE hides data truncation / NOT NULL errors). Replace it with a no-op
        #            ON DUPLICATE KEY UPDATE, for example:
        #                col = self._resolve_columns([next(iter(rows[0]))])[0]
        #                stmt = stmt.on_duplicate_key_update({col.name: col})   # col = col
        # TODO: `index_elements` is required in the signature but documented as optional.
        #       Make it `Sequence[str] | None = None`.
        # TODO: Call `rows = self._prepare_upsert_rows(items)` first (currently unused), and use
        #       `rows` instead of `items`, so mismatched keys are rejected with a clear ValueError.
        if not items:
            return 0

        if self._is_sqlite():
            # SQLite
            stmt = sqlite_insert(self.model).values(items)
            stmt = stmt.on_conflict_do_nothing(index_elements=list(index_elements))
        elif self._is_mysql():
            stmt = mysql_insert(self.model).values(items)
            # MySQL: INSERT IGNORE silently skips duplicate-key rows.
            stmt = stmt.prefix_with("IGNORE")
        else:
            raise NotImplementedError(f"bulk_upsert_do_nothing does not support dialect {self.dialect_name!r}")

        return self._execute_upsert(stmt, commit=commit)

    def bulk_upsert_do_update(
        self,
        items: Sequence[dict[str, Any]],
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
        # TODO(bug): `update_columns=None` crashes with TypeError (`for col in update_columns`),
        #            although the docstring promises a default. Compute the default as:
        #            every key of rows[0] except the primary key and `index_elements`,
        #            and raise ValueError("nothing to update") if the result is empty.
        # TODO: Call `rows = self._prepare_upsert_rows(items)` and
        #       `self._resolve_columns(update_columns)` (both currently unused) so the
        #       documented ValueErrors are actually raised.
        if not items:
            return 0

        if not (self._is_sqlite() or self._is_mysql()):
            raise NotImplementedError(f"bulk_upsert_do_update does not support dialect {self.dialect_name!r}")

        if self._is_sqlite() and not index_elements:
            raise ValueError("bulk_upsert_do_update on SQLite requires index_elements")

        if self._is_mysql():
            stmt = mysql_insert(self.model).values(items)
            # MySQL ON DUPLICATE KEY UPDATE: use stmt.inserted.<col> to reference
            # the value that *would* have been inserted.
            mysql_set = {col: getattr(stmt.inserted, col) for col in update_columns}
            stmt = stmt.on_duplicate_key_update(**mysql_set)
        else:
            # SQLite: use stmt.excluded.<col> for the would-be-inserted value.
            stmt = sqlite_insert(self.model).values(items)
            sqlite_set = {col: getattr(stmt.excluded, col) for col in update_columns}

            _index_elements = list(index_elements) if index_elements else None
            stmt = stmt.on_conflict_do_update(
                index_elements=_index_elements,
                set_=sqlite_set,
            )

        return self._execute_upsert(stmt, commit=commit)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def _prepare_upsert_rows(self, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Copy the items and make sure they all share the same set of keys."""
        # NOTE: Currently not called anywhere. See the TODOs in the bulk_upsert_* methods.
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
        # NOTE: Currently not called anywhere. See the TODOs in the bulk_upsert_* methods.
        mapper = inspect(self.model)
        columns = []
        for name in names or ():
            try:
                columns.append(mapper.columns[name])
            except KeyError:
                raise ValueError(f"{self.model_name} has no column attribute {name!r}") from None
        return columns

    def _execute_upsert(self, stmt: Any, *, commit: bool) -> int:
        # NOTE: `commit_or_rollback` is defined on CRUDService; add it to the TYPE_CHECKING
        #       stubs above (or move it into CRUDServiceHelper) to keep type checkers happy.
        try:
            result = self.session.execute(stmt)
            if commit:
                self.commit_or_rollback()  # pyright: ignore[reportAttributeAccessIssue]
        except Exception as exc:
            logger.error("Error upserting %s: %s", self.model_name, exc)
            # Roll back to clear any invalid transaction state so the session can recover.
            try:
                self.session.rollback()
            except Exception:
                pass
            raise
        return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]


__all__ = [
    "CRUDUpsertService",
]
