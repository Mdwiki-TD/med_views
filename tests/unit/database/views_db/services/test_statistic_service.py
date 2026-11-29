"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

import pytest

from src.app.database.views_db.services.statistic_service import (
    StatisticService,
)


@pytest.fixture
def statistic_service(db_service):
    """Create an aggregation service for testing."""
    with db_service.use(StatisticService) as service:
        yield service


class TestAggregationService:
    """Tests for StatisticService."""

    def test_cache_statistics(self, statistic_service):
        """Test caching statistics."""
        statistic_service.cache_statistics(
            lang="en",
            year=2024,
            articles=100,
            empty_views=20,
            not_empty_views=80,
            hash_count=5,
            total_views=10000,
        )

        cached = statistic_service.get_cached_statistics("en", 2024)
        assert cached is not None
        assert cached["articles"] == 100
        assert cached["total_views"] == 10000

    def test_cache_statistics_upsert_with_year_zero(self, statistic_service):
        """Test that year=0 (all-years summary) upserts correctly."""
        statistic_service.cache_statistics(
            lang="en",
            year=0,
            articles=100,
            empty_views=20,
            not_empty_views=80,
            hash_count=5,
            total_views=10000,
        )
        # Second call should update, not insert a duplicate
        statistic_service.cache_statistics(
            lang="en",
            year=0,
            articles=200,
            empty_views=40,
            not_empty_views=160,
            hash_count=10,
            total_views=20000,
        )

        cached = statistic_service.get_cached_statistics("en", 0)
        assert cached is not None
        assert cached["articles"] == 200
        assert cached["total_views"] == 20000
