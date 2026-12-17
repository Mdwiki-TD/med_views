"""
Shared helpers for the CRUD service classes (dialect detection, small validators).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class CRUDServiceHelper:
    """
    Dialect helpers and small validators shared by the CRUD classes.

    This class is a mixin: it expects the concrete class to provide
    ``self.session`` (set in ``CRUDService.__init__``).
    """

    # Provided by CRUDService.__init__; declared here for type checkers only.
    session: Session | Any

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def _utc_now(replace_tzinfo: bool = True) -> datetime:
        """Naive UTC now, comparable with the DB's naive timestamps."""
        now = datetime.now(UTC)
        if replace_tzinfo:
            now = now.replace(tzinfo=None)
        return now

    @staticmethod
    def validate_or_raise(_match_empty: bool = True, **kwargs) -> None:
        # NOTE: With _match_empty=True this also rejects 0, False, "" and [], which is
        #       often surprising for numeric/boolean fields. Consider a clearer name or
        #       a separate `require_not_none()` for the `is None` check only.
        # NOTE: This does not depend on the session or the model, so it could be a plain
        #       module-level function instead of a method on the helper.
        for x, v in kwargs.items():
            # (if not v) will catch (None, 0, [], {}, etc.)
            if (_match_empty and not v) or v is None:
                raise ValueError(f"{x.capitalize()} is required")

    # ------------------------------------------------------------------
    # Dialect helpers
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
        # NOTE: `column` is interpolated into raw SQL. It must always be a trusted
        #       identifier (never user input). Consider validating it against a
        #       identifier regex, or switching to `func.extract("year", col)` /
        #       a dialect-aware SQLAlchemy expression instead of a raw string.
        # NOTE: Nothing in the generic CRUD code uses this. If only a few services need
        #       it, consider moving it next to them.
        if self._is_sqlite():
            return f"CAST(strftime('%Y', {column}) AS INTEGER)"
        return f"YEAR({column})"


__all__ = [
    "CRUDServiceHelper",
]
