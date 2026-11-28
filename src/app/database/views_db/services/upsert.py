"""
Dialect-agnostic upsert helpers for SQLite and MySQL/MariaDB.

SQLAlchemy's ``on_conflict_do_nothing`` / ``on_conflict_do_update`` live on
the dialect-specific ``insert()`` constructs (``sqlite.insert``, ``mysql.insert``).
This module selects the correct one at runtime based on the session's bound engine.
"""

from __future__ import annotations

from typing import Any, Sequence

from sqlalchemy import Table
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.orm import Session


def _dialect_name(session: Session) -> str:
    """Return the lowercase dialect name for the session's bound engine."""
    return session.get_bind().dialect.name


def is_mysql(session: Session) -> bool:
    """Return True if the session is bound to a MySQL or MariaDB engine."""
    return _dialect_name(session) in ("mysql", "mariadb")


def is_sqlite(session: Session) -> bool:
    """Return True if the session is bound to a SQLite engine."""
    return _dialect_name(session) == "sqlite"


def upsert_do_nothing(
    session: Session,
    table: Table,
    data: Sequence[dict[str, Any]],
    index_elements: Sequence[str],
) -> int:
    """
    INSERT … ON CONFLICT DO NOTHING.

    Works on both SQLite and MySQL/MariaDB.

    Returns:
        int: Number of rows actually inserted (rowcount).
    """
    if is_mysql(session):
        stmt = mysql_dialect.insert(table).values(data)
        # MySQL: INSERT IGNORE silently skips duplicate-key rows.
        stmt = stmt.prefix_with("IGNORE")
        result = session.execute(stmt)
        return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]

    # SQLite
    stmt = sqlite_dialect.insert(table).values(data)
    stmt = stmt.on_conflict_do_nothing(index_elements=list(index_elements))
    result = session.execute(stmt)
    return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]


def upsert_do_update(
    session: Session,
    table: Table,
    data: Sequence[dict[str, Any]],
    index_elements: Sequence[str],
    update_columns: Sequence[str],
) -> int:
    """
    INSERT … ON CONFLICT … DO UPDATE SET <update_columns> = excluded.<col>.

    Works on both SQLite and MySQL/MariaDB.  The caller specifies which
    columns to update by *name*; the helper builds the correct
    ``excluded``/``inserted`` references for each dialect.

    Args:
        session: Active SQLAlchemy session.
        table: SQLAlchemy Table object (e.g. ``View.__table__``).
        data: Rows to insert.
        index_elements: Columns forming the unique key for conflict detection.
        update_columns: Column names to set on conflict. Each will be set to
            the value from the would-be-inserted row.

    Returns:
        int: rowcount from the execute call.
    """
    if is_mysql(session):
        stmt = mysql_dialect.insert(table).values(data)
        # MySQL ON DUPLICATE KEY UPDATE: use stmt.inserted.<col> to reference
        # the value that *would* have been inserted.
        mysql_set = {col: getattr(stmt.inserted, col) for col in update_columns}
        stmt = stmt.on_duplicate_key_update(**mysql_set)
        result = session.execute(stmt)
        return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]

    # SQLite
    stmt = sqlite_dialect.insert(table).values(data)
    sqlite_set = {col: getattr(stmt.excluded, col) for col in update_columns}
    stmt = stmt.on_conflict_do_update(
        index_elements=list(index_elements),
        set_=sqlite_set,
    )
    result = session.execute(stmt)
    return result.rowcount  # pyright: ignore[reportAttributeAccessIssue]


__all__ = [
    "upsert_do_nothing",
    "upsert_do_update",
    "is_mysql",
    "is_sqlite",
]
