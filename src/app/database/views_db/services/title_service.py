"""
Title service for CRUD operations on article titles (revised).

Uses CRUDService for read/delete operations and dialect-agnostic bulk upsert.
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select

from ..models import Title
from .crud_service import CRUDService
from .database_service import DatabaseService

logger = logging.getLogger(__name__)


class TitleCRUD(CRUDService[Title]):
    """CRUD operations bound to the Title model."""

    model = Title


class TitleService:
    """
    Service for CRUD operations on article titles.

    Provides methods for inserting, querying, and managing article titles
    in the database. Delegates to TitleCRUD (a CRUDService[Title]) for standard operations.
    """

    model = Title

    def __init__(self, db_service: DatabaseService | None = None) -> None:
        """
        Initialize the title service.

        Parameters:
            db_service: Database service instance. If None, uses singleton.
        """
        self.db_service = db_service or DatabaseService.get_instance()

    def insert_titles(self, lang: str, titles: list[str], chunk_size: int = 1000) -> int:
        """
        Insert titles for a language in bulk.

        Uses dialect-agnostic upsert (works on SQLite and MySQL/MariaDB).

        Parameters:
            lang: Language code.
            titles: List of article titles.
            chunk_size: Number of titles to insert per transaction.

        Returns:
            int: Number of titles inserted/updated.
        """
        if not titles:
            return 0

        inserted_count = 0

        with self.db_service.get_session() as session:
            crud = TitleCRUD(session)
            # Process in chunks to avoid memory issues
            for i in range(0, len(titles), chunk_size):
                chunk = titles[i : i + chunk_size]

                # Normalize titles (replace underscores with spaces)
                data = [{"lang": lang, "title": title.replace("_", " ")} for title in chunk]

                # Dialect-agnostic bulk upsert (SQLite + MySQL)
                rowcount = crud.bulk_upsert_do_nothing(
                    items=data,
                    index_elements=["lang", "title"],
                )
                inserted_count += rowcount

                logger.debug("Inserted %d titles for %s", rowcount, lang)

        logger.info("Inserted %d titles for %s", inserted_count, lang)
        return inserted_count

    def get_titles_for_language(self, lang: str) -> list[str]:
        """
        Get all titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            list[str]: List of article titles.
        """
        with self.db_service.get_session() as session:
            stmt = select(Title.title).where(Title.lang == lang)
            result = session.execute(stmt).scalars().all()
            return list(result)

    def get_title_count_for_language(self, lang: str) -> int:
        """
        Get the count of titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            int: Number of titles.
        """
        with self.db_service.get_session() as session:
            return TitleCRUD(session).count(filters={"lang": lang})

    def get_all_language_counts(self) -> dict[str, int]:
        """
        Get title counts for all languages.

        Returns:
            dict[str, int]: Mapping of language code to title count.
        """
        with self.db_service.get_session() as session:
            stmt = select(Title.lang, func.count(Title.title)).group_by(Title.lang)
            results = session.execute(stmt).all()
            return dict(results)

    def delete_titles_for_language(self, lang: str) -> int:
        """
        Delete all titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            int: Number of titles deleted.
        """
        with self.db_service.get_session() as session:
            deleted_count = TitleCRUD(session).delete_by(lang=lang)
            logger.info("Deleted %d titles for %s", deleted_count, lang)
            return deleted_count

    def title_exists(self, lang: str, title: str) -> bool:
        """
        Check if a title exists for a language.

        Parameters:
            lang: Language code.
            title: Article title.

        Returns:
            bool: True if title exists, False otherwise.
        """
        normalized_title = title.replace("_", " ")
        with self.db_service.get_session() as session:
            return TitleCRUD(session).exists(lang=lang, title=normalized_title)


__all__ = [
    "TitleCRUD",
    "TitleService",
]
