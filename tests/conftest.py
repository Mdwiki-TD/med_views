"""Test configuration for the test-suite."""

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# Add the main directory to the python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["MDWIKI_USERNAME"] = "test"
os.environ["DATABASE_URI"] = "sqlite:///memory"

from src.app.database.views_db.services import (
    DatabaseService,
)


@pytest.fixture
def engine():
    """Create an in-memory SQLite engine with all tables."""
    eng = create_engine("sqlite:///:memory:")
    from src.app.database.views_db.models import BaseModel

    BaseModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    """Provide a transactional session."""
    sess = Session(engine)
    yield sess
    sess.close()


@pytest.fixture
def db_service(tmp_path):
    """Create a temporary database service for testing."""
    db_path = tmp_path / "test.db"
    database_url = f"sqlite:///{db_path}"
    service = DatabaseService(database_url)
    service.initialize()
    yield service
    DatabaseService.reset_instance()
