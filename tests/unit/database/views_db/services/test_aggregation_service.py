"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

import pytest

from src.app.database.views_db.services import (
    AggregationService,
    ViewService,
)


@pytest.fixture
def aggregation_service(db_service):
    """Create an aggregation service for testing."""
    return AggregationService(db_service)


@pytest.fixture
def view_service(db_service):
    """Create a view service for testing."""
    return ViewService(db_service)


class TestAggregationService:
    """Tests for AggregationService."""

    def test_compute_language_counts(self, view_service, aggregation_service):
        """Test computing language counts."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        counts = aggregation_service.compute_language_counts("en", 2024, "all_agents")
        assert counts["total_views"] == 300

    def test_cache_language_counts(self, view_service, aggregation_service):
        """Test caching language counts."""
        views_data = {"Article One": 100, "Article Two": 200}
        view_service.insert_views("en", 2024, views_data, "all_agents")

        # Compute and cache
        counts = aggregation_service.compute_language_counts("en", 2024, "all_agents")
        aggregation_service.cache_language_counts("en", 2024, "all_agents", counts["total_views"])

        # Retrieve cached
        cached = aggregation_service.get_cached_language_counts("en", 2024, "all_agents")
        assert cached is not None
        assert cached["total_views"] == 300

    def test_get_all_language_counts_for_year(self, view_service, aggregation_service):
        """Test getting all language counts for a year."""
        view_service.insert_views("en", 2024, {"Article One": 100}, "all_agents")
        view_service.insert_views("fr", 2024, {"Article Un": 200}, "all_agents")

        # Compute and cache
        for lang in ["en", "fr"]:
            counts = aggregation_service.compute_language_counts(lang, 2024, "all_agents")
            aggregation_service.cache_language_counts(lang, 2024, "all_agents", counts["total_views"])

        # Retrieve all
        all_counts = aggregation_service.get_all_language_counts_for_year(2024, "all_agents")
        assert "en" in all_counts
        assert "fr" in all_counts
        assert all_counts["fr"] == 200  # Sorted descending

    def test_cache_statistics(self, aggregation_service):
        """Test caching statistics."""
        aggregation_service.cache_statistics(
            lang="en",
            year=2024,
            articles=100,
            empty_views=20,
            not_empty_views=80,
            hash_count=5,
            total_views=10000,
        )

        cached = aggregation_service.get_cached_statistics("en", 2024)
        assert cached is not None
        assert cached["articles"] == 100
        assert cached["total_views"] == 10000

    def test_cache_statistics_upsert_with_year_zero(self, aggregation_service):
        """Test that year=0 (all-years summary) upserts correctly."""
        aggregation_service.cache_statistics(
            lang="en",
            year=0,
            articles=100,
            empty_views=20,
            not_empty_views=80,
            hash_count=5,
            total_views=10000,
        )
        # Second call should update, not insert a duplicate
        aggregation_service.cache_statistics(
            lang="en",
            year=0,
            articles=200,
            empty_views=40,
            not_empty_views=160,
            hash_count=10,
            total_views=20000,
        )

        cached = aggregation_service.get_cached_statistics("en", 0)
        assert cached is not None
        assert cached["articles"] == 200
        assert cached["total_views"] == 20000
