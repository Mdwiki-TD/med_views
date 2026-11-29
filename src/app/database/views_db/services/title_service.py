"""
Title service for CRUD operations on article titles (revised).

Inherits CRUDService[Title] directly and works on the session it is given.
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..crud_service import CRUDService
from ..models import Title

logger = logging.getLogger(__name__)


class TitleService(CRUDService[Title]):
    """
    Service for CRUD operations on article titles.

    Bound to a single session: ``TitleService(session)``. The caller owns the
    transaction (e.g. ``with db_service.use(TitleService) as titles: ...``).
    """

    model = Title

    def __init__(self, session: Session) -> None:
        super().__init__(session)

    def insert_titles(
        self,
        lang: str,
        titles: list[str],
        chunk_size: int = 1000,
    ) -> int:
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

        # Process in chunks to avoid memory issues
        for i in range(0, len(titles), chunk_size):
            chunk = titles[i : i + chunk_size]

            # Normalize titles (replace underscores with spaces)
            data = [{"lang": lang, "title": title.replace("_", " ")} for title in chunk]

            # Dialect-agnostic bulk upsert (SQLite + MySQL)
            rowcount = self.bulk_upsert_do_nothing(
                items=data,
                index_elements=["lang", "title"],
            )
            inserted_count += rowcount

            logger.debug("Inserted %d titles for %s", rowcount, lang)

        logger.debug("Inserted %d titles for %s", inserted_count, lang)
        return inserted_count

    def get_titles_for_language(self, lang: str) -> list[str]:
        """
        Get all titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            list[str]: List of article titles.
        """
        stmt = select(Title.title).where(Title.lang == lang)
        return list(self.session.execute(stmt).scalars().all())

    def get_title_count_for_language(self, lang: str) -> int:
        """
        Get the count of titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            int: Number of titles.
        """
        return self.count(filters={"lang": lang})

    def get_all_language_counts(self) -> dict[str, int]:
        """
        Get title counts for all languages.

        Returns:
            dict[str, int]: Mapping of language code to title count.
        """
        stmt = select(Title.lang, func.count(Title.title)).group_by(Title.lang)
        return dict(self.session.execute(stmt).all())

    def delete_titles_for_language(self, lang: str) -> int:
        """
        Delete all titles for a language.

        Parameters:
            lang: Language code.

        Returns:
            int: Number of titles deleted.
        """
        deleted_count = self.delete_by(lang=lang)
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
        return self.exists(lang=lang, title=normalized_title)


__all__ = [
    "TitleService",
]
