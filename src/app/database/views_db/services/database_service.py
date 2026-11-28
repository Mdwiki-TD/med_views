"""
Database service for initialization and session management (revised).
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from ..models.base import BaseModel

logger = logging.getLogger(__name__)

# Global engine and session factory initialized via init_db().
engine: Engine | None = None
SessionLocal: sessionmaker[Session] | None = None


def init_db(database_url: str, **engine_kwargs: Any) -> sessionmaker[Session]:
    """Initialize the SQLAlchemy engine and session factory."""
    global engine, SessionLocal

    # Dispose old engine to release connections before replacing it
    if engine is not None:
        engine.dispose()

    # expire_on_commit=False preserves behavior where objects remain accessible
    # after commit without triggering new queries.
    engine = create_engine(database_url, **engine_kwargs)
    SessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return SessionLocal


class DatabaseService:
    """
    Service for database initialization and session management.

    Handles engine creation, table initialization, and provides session
    context managers for database operations.
    """

    _instance = None

    def __init__(self, database_url: str) -> None:
        """Initialize the database service."""
        self.database_url = database_url
        self._engine = None
        self._session_factory = None

    @classmethod
    def get_instance(cls, database_url: str | None = None) -> DatabaseService:
        """
        Get or create a singleton instance of DatabaseService.
        """
        if cls._instance is None:
            if database_url is None:
                raise ValueError("database_url is required on first call to get_instance()")
            cls._instance = cls(database_url)

        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        global engine
        if cls._instance is not None and cls._instance._session_factory is not None:
            if engine is not None:
                engine.dispose()
        cls._instance = None

    def initialize(self) -> sessionmaker[Session]:
        """
        Initialize the database engine and create tables.

        Returns:
            sessionmaker: Session factory for creating database sessions.
        """
        if self._session_factory is not None:
            logger.debug("Database already initialized")
            return self._session_factory

        logger.info("Initializing database at %s", self.database_url)

        connect_args = {
            "check_same_thread": False,
        }

        if self.database_url.startswith(("mysql", "mariadb")):
            connect_args = {
                "connect_timeout": 10,
                "read_timeout": 120,
                "write_timeout": 120,
                "charset": "utf8mb4",
            }

        # Initialize SQLAlchemy engine
        self._session_factory = init_db(
            self.database_url,
            connect_args=connect_args,
            echo=False,
        )

        # Set SQLite pragmas via connect event (applies to every connection)
        self._setup_pragma_events()

        # Create all tables
        self._create_tables()

        logger.info("Database initialized successfully")
        return self._session_factory

    def _setup_pragma_events(self) -> None:
        """Set SQLite pragmas via connect event (applies to every connection)."""
        global engine

        if self.database_url.startswith(("mysql", "mariadb")):
            return

        if engine is None:
            raise RuntimeError("Database engine not initialized")

        @event.listens_for(engine, "connect")
        def set_sqlite_pragmas(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        logger.debug("SQLite pragma events configured")

    def _create_tables(self) -> None:
        """Create all database tables."""
        global engine

        if engine is None:
            raise RuntimeError("Database engine not initialized")

        # Create all tables defined in models
        BaseModel.metadata.create_all(engine)

        logger.debug("Database tables created")

    @contextmanager
    def get_session(self) -> Generator[Session]:
        """
        Provide a transactional session context manager.

        Usage:
            with db_service.get_session() as session:
                session.add(record)
                # Auto-commits on successful exit, rolls back on exception
        """
        if self._session_factory is None:
            raise RuntimeError("Database not initialized. Call initialize() first.")

        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Session rolled back due to an error")
            raise
        finally:
            session.close()

    def get_session_factory(self) -> sessionmaker[Session]:
        """
        Get the session factory.

        Returns:
            sessionmaker: Session factory for creating database sessions.
        """
        if self._session_factory is None:
            raise RuntimeError("Database not initialized. Call initialize() first.")
        return self._session_factory

    def drop_all_tables(self) -> None:
        """
        Drop all database tables (useful for testing).

        WARNING: This will delete all data in the database.
        """
        global engine

        if engine is None:
            raise RuntimeError("Database engine not initialized")

        BaseModel.metadata.drop_all(engine)
        logger.warning("All database tables dropped")


__all__ = [
    "DatabaseService",
]
