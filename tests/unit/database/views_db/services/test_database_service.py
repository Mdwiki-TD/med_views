"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

from src.app.database.views_db.services.database_service import (
    DatabaseService,
)


class TestDatabaseService:
    """Tests for DatabaseService."""

    def test_initialize(self, tmp_path):
        """Test database initialization."""
        db_path = tmp_path / "test.db"
        database_url = f"sqlite:///{db_path}"
        service = DatabaseService(database_url)
        service.initialize()

        assert db_path.exists()
        DatabaseService.reset_instance()

    def test_singleton_pattern(self, tmp_path):
        """Test singleton pattern."""
        db_path = tmp_path / "test.db"

        database_url = f"sqlite:///{db_path}"
        service1 = DatabaseService.get_instance(database_url)
        service2 = DatabaseService.get_instance()

        assert service1 is service2
        DatabaseService.reset_instance()

    def test_get_session(self, db_service):
        """Test session context manager."""
        with db_service.get_session() as session:
            assert session is not None

    def test_session_rollback_on_error(self, db_service):
        """Test that session rolls back on error."""
        try:
            with db_service.get_session() as session:
                # This will cause an error
                session.execute("INVALID SQL")
        except Exception:
            pass

        # Should be able to get a new session
        with db_service.get_session() as session:
            assert session is not None
