"""
View service for CRUD operations on article views (corrected).

Inherits CRUDService[View] directly and works on the session it is given.
"""

from __future__ import annotations

import logging
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..crud_service import CRUDService
from ..models import View

logger = logging.getLogger(__name__)

AgentType = Literal["all_agents", "users_agents"]


class ViewService(CRUDService[View]):
    """
    Service for CRUD operations on article views.

    Provides methods for inserting, querying, and managing view counts
    for both agent types using a single View table.

    Bound to a single session: ``ViewService(session)``. The caller owns the
    transaction (e.g. ``with db_service.use(ViewService) as views: ...``).
    """

    model = View

    def __init__(self, session: Session) -> None:
        super().__init__(session)

    def insert_views(
        self,
        lang: str,
        year: int,
        views_data: dict[str, int],
        agent_type: AgentType,
        chunk_size: int = 1000,
    ) -> int:
        """
        Insert view counts for a language and year in bulk.

        Uses dialect-agnostic upsert (works on SQLite and MySQL/MariaDB).

        Parameters:
            lang: Language code.
            year: Year.
            views_data: Mapping of title to view count.
            agent_type: Type of agent data ('all_agents' or 'users_agents').
            chunk_size: Number of records to insert per chunk.

        Returns:
            int: Driver-reported affected rows (on MySQL an updated row counts as 2).
        """
        if not views_data:
            return 0

        inserted_count = 0

        # Process in chunks
        items = list(views_data.items())
        for i in range(0, len(items), chunk_size):
            chunk = items[i : i + chunk_size]

            # Prepare data for bulk insert (normalize titles)
            data = [
                {
                    "lang": lang,
                    "title": title.replace("_", " "),
                    "year": year,
                    "agent_type": agent_type,
                    "views": views,
                }
                for title, views in chunk
            ]

            # Dialect-agnostic bulk upsert (SQLite + MySQL)
            rowcount = self.bulk_upsert_do_update(
                data,
                index_elements=["lang", "title", "year", "agent_type"],
                update_columns=["views"],
            )
            inserted_count += rowcount

            logger.debug("Inserted %d views for %s/%s", rowcount, lang, year)

        logger.debug("Inserted %d views for %s/%s (%s)", inserted_count, lang, year, agent_type)
        return inserted_count

    def get_views_for_language_year(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
    ) -> dict[str, int]:
        """
        Get view counts for a language and year.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.

        Returns:
            dict[str, int]: Mapping of title to view count.
        """
        stmt = select(View.title, View.views).where(
            View.lang == lang,
            View.year == year,
            View.agent_type == agent_type,
        )
        return dict(self.session.execute(stmt).all())

    def get_total_views_for_language_year(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
    ) -> int:
        """
        Get total view count for a language and year.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.

        Returns:
            int: Total view count.
        """
        stmt = select(func.sum(View.views)).where(
            View.lang == lang,
            View.year == year,
            View.agent_type == agent_type,
        )
        result = self.session.execute(stmt).scalar_one_or_none()
        return result or 0

    def get_title_count_for_language_year(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
        min_views: int = 0,
    ) -> int:
        """
        Get count of titles with views for a language and year.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.
            min_views: Minimum view count filter.

        Returns:
            int: Number of titles.
        """
        stmt = select(func.count(View.title)).where(
            View.lang == lang,
            View.year == year,
            View.agent_type == agent_type,
            View.views > min_views,
        )
        return self.session.execute(stmt).scalar_one()

    def delete_views_for_language_year(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
    ) -> int:
        """
        Delete all views for a language and year.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.

        Returns:
            int: Number of records deleted.
        """
        deleted_count = self.delete_by(
            lang=lang,
            year=year,
            agent_type=agent_type,
        )
        logger.info("Deleted %d views for %s/%s (%s)", deleted_count, lang, year, agent_type)
        return deleted_count


__all__ = [
    "ViewService",
    "AgentType",
]
