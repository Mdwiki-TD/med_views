""" """

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class CRUDServiceHelper:

    @staticmethod
    def validate_or_raise(_match_empty: bool = True, **kwargs) -> None:
        for x, v in kwargs.items():
            # (if not v) will catch (None, 0, [], {}, etc.)
            if (_match_empty and not v) or v is None:
                raise ValueError(f"{x.capitalize()} is required")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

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


__all__ = [
    "CRUDServiceHelper",
]
