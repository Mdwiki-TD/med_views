"""
Language count service for computing and caching per-language view totals.

Inherits CRUDService[LanguageCount] directly and works on the session it is given.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..crud_service import CRUDService
from ..models import LanguageCount, View
from .view_service import AgentType

logger = logging.getLogger(__name__)


class LanguageCountService(CRUDService[LanguageCount]):
    """
    Service for computing and caching language counts.

    Bound to a single session: ``LanguageCountService(session)``. The caller owns the
    transaction (e.g. ``with db_service.use(LanguageCountService) as counts: ...``).
    """

    model = LanguageCount

    def __init__(self, session: Session) -> None:
        super().__init__(session)

    def compute_language_counts(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
    ) -> dict[str, Any]:
        """
        Compute aggregated counts for a language and year.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.

        Returns:
            dict: Aggregated counts including total_views.
        """
        stmt = select(func.sum(View.views).label("total_views")).where(
            View.lang == lang, View.year == year, View.agent_type == agent_type
        )
        result = self.session.execute(stmt).one()

        return {
            "total_views": result.total_views or 0,
        }

    def cache_language_counts(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
        total_views: int,
    ) -> None:
        """
        Cache language counts in the database.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.
            total_views: Total view count.
        """
        data = {
            "lang": lang,
            "year": year,
            "agent_type": agent_type,
            "total_views": total_views,
        }
        self.bulk_upsert_do_update(
            items=[data],
            index_elements=["lang", "year", "agent_type"],
            update_columns=["total_views"],
        )

        logger.debug("Cached language counts for %s/%s (%s)", lang, year, agent_type)

    def get_cached_language_counts(
        self,
        lang: str,
        year: int,
        agent_type: AgentType,
    ) -> dict[str, Any] | None:
        """
        Get cached language counts from the database.

        Parameters:
            lang: Language code.
            year: Year.
            agent_type: Type of agent data.

        Returns:
            dict | None: Cached counts or None if not found.
        """
        stmt = select(LanguageCount).where(
            LanguageCount.lang == lang,
            LanguageCount.year == year,
            LanguageCount.agent_type == agent_type,
        )
        result = self.session.execute(stmt).scalar_one_or_none()

        if result is None:
            return None

        return {
            "total_views": result.total_views,
        }

    def get_all_language_counts_for_year(
        self,
        year: int,
        agent_type: AgentType,
    ) -> dict[str, int]:
        """
        Get cached language counts for all languages in a year.

        Parameters:
            year: Year.
            agent_type: Type of agent data.

        Returns:
            dict[str, int]: Mapping of language code to total views, sorted descending.
        """
        stmt = (
            select(LanguageCount.lang, LanguageCount.total_views)
            .where(LanguageCount.year == year, LanguageCount.agent_type == agent_type)
            .order_by(LanguageCount.total_views.desc())
        )
        results = self.session.execute(stmt).all()
        return dict(results)


__all__ = [
    "LanguageCountService",
]
