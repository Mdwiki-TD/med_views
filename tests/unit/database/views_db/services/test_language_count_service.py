"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

import pytest

from src.app.database.views_db.services import (
    LanguageCountService,
    ViewService,
)


@pytest.fixture
def language_count_service(db_service):
    with db_service.use(LanguageCountService) as service:
        yield service


@pytest.fixture
def view_service(db_service):
    """Create a view service for testing."""
    with db_service.use(ViewService) as service:
        yield service


class TestLanguageCountService:
    """Tests for LanguageCountService."""

    def test_compute_language_counts(self, view_service, language_count_service):
        """Test computing language counts."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        counts = language_count_service.compute_language_counts("en", 2024, "all_agents")
        assert counts["total_views"] == 300

    def test_cache_language_counts(self, view_service, language_count_service):
        """Test caching language counts."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        # Compute and cache
        counts = language_count_service.compute_language_counts("en", 2024, "all_agents")
        language_count_service.cache_language_counts("en", 2024, "all_agents", counts["total_views"])

        # Retrieve cached
        cached = language_count_service.get_cached_language_counts("en", 2024, "all_agents")
        assert cached is not None
        assert cached["total_views"] == 300

    def test_get_all_language_counts_for_year(self, view_service, language_count_service):
        """Test getting all language counts for a year."""
        view_service.insert_views("en", 2024, {"Article One": 100}, "all_agents")
        view_service.insert_views("fr", 2024, {"Article Un": 200}, "all_agents")

        # Compute and cache
        for lang in ["en", "fr"]:
            counts = language_count_service.compute_language_counts(lang, 2024, "all_agents")
            language_count_service.cache_language_counts(lang, 2024, "all_agents", counts["total_views"])

        # Retrieve all
        all_counts = language_count_service.get_all_language_counts_for_year(2024, "all_agents")
        assert "en" in all_counts
        assert "fr" in all_counts
        assert all_counts["fr"] == 200  # Sorted descending
