"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

import pytest

from src.app.database.views_db.services.view_service import (
    ViewService,
)


@pytest.fixture
def view_service(db_service):
    """Create a view service for testing."""
    with db_service.use(ViewService) as service:
        yield service


class TestViewService:
    """Tests for ViewService."""

    def test_insert_views_all_agents(self, view_service):
        """Test inserting views for all_agents."""
        views_data = {"Article One": 100, "Article Two": 200}
        count = view_service.insert_views("en", 2024, views_data, "all_agents")
        assert count == 2

    def test_insert_views_users_agents(self, view_service):
        """Test inserting views for users_agents."""
        views_data = {"Article One": 100, "Article Two": 200}
        count = view_service.insert_views("en", 2024, views_data, "users_agents")
        assert count == 2

    def test_get_views_for_language_year(self, view_service):
        """Test retrieving views for a language and year."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        retrieved = view_service.get_views_for_language_year("en", 2024, "all_agents")
        assert retrieved == views_data

    def test_get_total_views_for_language_year(self, view_service):
        """Test getting total views for a language and year."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        total = view_service.get_total_views_for_language_year("en", 2024, "all_agents")
        assert total == 300

    def test_get_title_count_for_language_year(self, view_service):
        """Test getting title count for a language and year."""
        views_data = {"Article One": 100, "Article Two": 200, "Article Three": 300}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        count = view_service.get_title_count_for_language_year("en", 2024, "all_agents")
        assert count == 3

    def test_delete_views_for_language_year(self, view_service):
        """Test deleting views for a language and year."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        deleted = view_service.delete_views_for_language_year("en", 2024, "all_agents")
        assert deleted == 2

        total = view_service.get_total_views_for_language_year("en", 2024, "all_agents")
        assert total == 0

    def test_upsert_views(self, view_service):
        """Test that upserting views updates existing records."""
        views_data1 = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data1, "all_agents")

        # Upsert with new values
        views_data2 = {"Article One": 150, "Article Two": 250}
        view_service.insert_views("en", 2024, views_data2, "all_agents")

        # Verify updated values
        retrieved = view_service.get_views_for_language_year("en", 2024, "all_agents")
        assert retrieved["Article One"] == 150
        assert retrieved["Article Two"] == 250
