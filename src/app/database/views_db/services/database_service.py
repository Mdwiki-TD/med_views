"""
Database service for initialization and session management.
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


def _is_mysql(database_url: str) -> bool:
    return database_url.startswith(("mysql", "mariadb"))


def _build_engine(database_url: str, **engine_kwargs: Any) -> Engine:
    """Create an engine and attach SQLite pragmas when applicable."""
    engine = create_engine(database_url, **engine_kwargs)

    # Set SQLite pragmas via connect event (applies to every connection)

    if not _is_mysql(database_url):

        @event.listens_for(engine, "connect")
        def set_sqlite_pragmas(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        logger.debug("SQLite pragma events configured")

    return engine


class DatabaseService:
    """
    Service for database initialization and session management.

    Owns the engine and session factory as instance state, so no module-level
    globals are needed.
    """

    _instance: DatabaseService | None = None

    def __init__(self, database_url: str) -> None:
        """Initialize the database service."""
        self.database_url = database_url
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

    # ------------------------------------------------------------------
    # Singleton handling
    # ------------------------------------------------------------------
    @classmethod
    def get_instance(cls, database_url: str | None = None) -> DatabaseService:
        """Get or create the singleton instance of DatabaseService."""
        if cls._instance is None:
            if database_url is None:
                raise ValueError("database_url is required on first call to get_instance()")
            cls._instance = cls(database_url)
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Dispose the current engine and drop the singleton (useful for testing)."""
        if cls._instance is not None:
            cls._instance.dispose()
        cls._instance = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def initialize(self) -> sessionmaker[Session]:
        """Create the engine, session factory and tables (idempotent)."""
        if self._session_factory is not None:
            logger.debug("Database already initialized")
            return self._session_factory

        logger.info("Initializing database at %s", self.database_url)

        if _is_mysql(self.database_url):
            connect_args: dict[str, Any] = {
                "connect_timeout": 10,
                "read_timeout": 120,
                "write_timeout": 120,
                "charset": "utf8mb4",
            }
        else:
            connect_args = {"check_same_thread": False}

        self._engine = _build_engine(
            self.database_url,
            connect_args=connect_args,
            echo=False,
        )
        # expire_on_commit=False keeps objects accessible after commit
        # without triggering new queries.
        self._session_factory = sessionmaker(
            bind=self._engine,
            autoflush=False,
            expire_on_commit=False,
        )

        # Create all tables defined in models
        BaseModel.metadata.create_all(self._engine)
        logger.debug("Database tables created")

        logger.info("Database initialized successfully")
        return self._session_factory

    def dispose(self) -> None:
        """Release all pooled connections and clear the initialized state."""
        if self._engine is not None:
            self._engine.dispose()
        self._engine = None
        self._session_factory = None

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------
    @property
    def engine(self) -> Engine:
        if self._engine is None:
            raise RuntimeError("Database not initialized. Call initialize() first.")
        return self._engine

    @contextmanager
    def get_session(self) -> Generator[Session]:
        """
        Provide a transactional session context manager.

        Commits on success, rolls back on exception.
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

    @contextmanager
    def use[S](self, service_cls: type[S]) -> Generator[S]:
        """
        Yield ``service_cls`` bound to a transactional session.

        Usage:
            with db_service.use(TitleService) as titles:
                titles.insert_titles("en", data)
        """
        with self.get_session() as session:
            yield service_cls(session)  # pyright: ignore[reportCallIssue]


__all__ = [
    "DatabaseService",
]
