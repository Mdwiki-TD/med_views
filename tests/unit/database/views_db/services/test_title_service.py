"""
Tests for database services (revised for corrected schema).
"""

from __future__ import annotations

import pytest

from src.app.database.views_db.services.title_service import (
    TitleService,
)


@pytest.fixture
def title_service(db_service):
    """Create a title service for testing."""
    with db_service.use(TitleService) as service:
        yield service


class TestTitleService:
    """Tests for TitleService."""

    def test_insert_titles(self, title_service):
        """Test inserting titles."""
        titles = ["Article One", "Article Two", "Article Three"]
        count = title_service.insert_titles("en", titles)
        assert count == 3

    def test_insert_titles_with_underscores(self, title_service):
        """Test inserting titles with underscores (should be normalized)."""
        titles = ["Article_One", "Article_Two"]
        count = title_service.insert_titles("en", titles)
        assert count == 2

        # Verify underscores were replaced
        retrieved = title_service.get_titles_for_language("en")
        assert "Article One" in retrieved
        assert "Article Two" in retrieved

    def test_insert_titles_idempotent(self, title_service):
        """Test that inserting the same titles twice doesn't create duplicates."""
        titles = ["Article One", "Article Two"]

        count1 = title_service.insert_titles("en", titles)
        count2 = title_service.insert_titles("en", titles)

        assert count1 == 2
        # Second insert should not add duplicates (upsert does nothing)
        assert count2 == 0  # No new rows inserted
        total = title_service.get_title_count_for_language("en")
        assert total == 2

    def test_get_titles_for_language(self, title_service):
        """Test retrieving titles for a language."""
        titles = ["Article One", "Article Two", "Article Three"]
        title_service.insert_titles("en", titles)

        retrieved = title_service.get_titles_for_language("en")
        assert len(retrieved) == 3
        assert "Article One" in retrieved

    def test_get_title_count_for_language(self, title_service):
        """Test getting title count for a language."""
        titles = ["Article One", "Article Two"]
        title_service.insert_titles("en", titles)

        count = title_service.get_title_count_for_language("en")
        assert count == 2

    def test_get_all_language_counts(self, title_service):
        """Test getting title counts for all languages."""
        title_service.insert_titles("en", ["Article One", "Article Two"])
        title_service.insert_titles("fr", ["Article Un"])

        counts = title_service.get_all_language_counts()
        assert counts["en"] == 2
        assert counts["fr"] == 1

    def test_delete_titles_for_language(self, title_service):
        """Test deleting titles for a language."""
        titles = ["Article One", "Article Two"]
        title_service.insert_titles("en", titles)

        deleted = title_service.delete_titles_for_language("en")
        assert deleted == 2

        count = title_service.get_title_count_for_language("en")
        assert count == 0

    def test_title_exists(self, title_service):
        """Test checking if a title exists."""
        titles = ["Article One"]
        title_service.insert_titles("en", titles)

        assert title_service.title_exists("en", "Article One") is True
        assert title_service.title_exists("en", "Article Two") is False

    def test_title_exists_normalizes_underscores(self, title_service):
        """Test that title_exists normalizes underscores, matching insert_titles."""
        title_service.insert_titles("en", ["Article_One"])

        # Should find it with underscore form (normalized at query time)
        assert title_service.title_exists("en", "Article_One") is True
        # Should also find it with space form
        assert title_service.title_exists("en", "Article One") is True
