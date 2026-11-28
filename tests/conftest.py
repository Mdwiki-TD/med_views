"""Test configuration for the test-suite."""

import os
import sys
from pathlib import Path

import pytest

# Add the main directory to the python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["MDWIKI_USERNAME"] = "test"
os.environ["DATABASE_URI"] = "sqlite:///memory"

from src.app.database.views_db.services import (
    DatabaseService,
)


@pytest.fixture
def db_service(tmp_path):
    """Create a temporary database service for testing."""
    db_path = tmp_path / "test.db"
    database_url = f"sqlite:///{db_path}"
    service = DatabaseService(database_url)
    service.initialize()
    yield service
    DatabaseService.reset_instance()
