"""
Tests for src.app.database.analytics.client module.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.app.database.analytics.client import WikiReplicaDB


def _build_mock_config(
    user: str = "user",
    password: str = "pass",
    use_sql: bool = True,
    can_use_sql: bool = True,
) -> MagicMock:
    """Create a mock Config object for analytics database tests."""
    mock_config = MagicMock()
    mock_config.analytics_database.user = user
    mock_config.analytics_database.password = password
    mock_config.analytics_database.use_sql = use_sql
    mock_config.analytics_database.can_use_sql.return_value = can_use_sql
    return mock_config


def _build_mock_maps(resolve_return: dict[str, str] | None = None) -> MagicMock:
    """Create a mock WikiReplicaMaps object for testing."""
    mock_maps = MagicMock()
    mock_maps.resolve_wiki.return_value = resolve_return
    return mock_maps


class TestWikiReplicaDBInit:
    """Tests for WikiReplicaDB.__init__."""

    def test_unknown_wiki_raises(self):
        """Test initialization raises ValueError for unknown wiki."""
        mock_maps = _build_mock_maps(resolve_return=None)
        mock_config = _build_mock_config()

        with pytest.raises(ValueError, match="Unknown wiki"):
            WikiReplicaDB(
                wiki_identifier="unknownwiki",
                safe_load=False,
                config=mock_config,
                maps=mock_maps,
            )

    def test_unknown_wiki_safe_load(self):
        """Test initialization with safe_load=True returns without error."""
        mock_maps = _build_mock_maps(resolve_return=None)
        mock_config = _build_mock_config()

        # Do not raise when safe_load is enabled.
        db = WikiReplicaDB(
            wiki_identifier="unknownwiki",
            safe_load=True,
            config=mock_config,
            maps=mock_maps,
        )
        # Keep the injected maps instance on the object.
        assert db.maps == mock_maps

    def test_resolves_wiki(self):
        """Test initialization resolves wiki and sets attributes."""
        mock_maps = _build_mock_maps(resolve_return={"dbname": "enwiki", "slice": "s1"})
        mock_config = _build_mock_config(user="user", password="pass")

        db = WikiReplicaDB(
            wiki_identifier="enwiki",
            config=mock_config,
            maps=mock_maps,
        )

        assert db.dbname == "enwiki_p"
        assert "s1" in db.host

    def test_default_slice(self):
        """Test initialization uses default slice if not in info."""
        mock_maps = _build_mock_maps(resolve_return={"dbname": "enwiki"})
        mock_config = _build_mock_config(user="user", password="pass")

        db = WikiReplicaDB(
            wiki_identifier="enwiki",
            config=mock_config,
            maps=mock_maps,
        )

        # Fall back to the default s1 slice when slice is omitted.
        assert "s1" in db.host


class TestWikiReplicaDBCanUseSQL:
    """Tests for WikiReplicaDB.can_use_sql."""

    def test_true(self):
        """Test can_use_sql returns True when configured."""
        mock_config = _build_mock_config(use_sql=True, can_use_sql=True)

        with patch(
            "src.app.database.analytics.client.Config.get_instance",
            return_value=mock_config,
        ):
            result = WikiReplicaDB.can_use_sql()

            assert result is True

    def test_false(self):
        """Test can_use_sql returns False when not configured."""
        mock_config = _build_mock_config(use_sql=False, can_use_sql=False)

        with patch(
            "src.app.database.analytics.client.Config.get_instance",
            return_value=mock_config,
        ):
            result = WikiReplicaDB.can_use_sql()

            assert result is False


class TestWikiReplicaDBLoad:
    """Tests for WikiReplicaDB.load."""

    def test_creates_instance(self):
        """Test load classmethod creates instance."""
        mock_maps = _build_mock_maps(resolve_return={"dbname": "enwiki", "slice": "s1"})
        mock_config = _build_mock_config(user="user", password="pass")

        with (
            patch(
                "src.app.database.analytics.client.WikiReplicaMaps.get_instance",
                return_value=mock_maps,
            ),
            patch(
                "src.app.database.analytics.client.Config.get_instance",
                return_value=mock_config,
            ),
        ):
            db = WikiReplicaDB.load("enwiki")

            assert isinstance(db, WikiReplicaDB)
