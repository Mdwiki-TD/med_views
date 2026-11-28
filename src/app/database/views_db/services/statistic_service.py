"""
Statistic service for caching and reading derived statistics.

Inherits CRUDService[Statistic] directly and works on the session it is given.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Statistic
from .crud_service import CRUDService

logger = logging.getLogger(__name__)


class StatisticService(CRUDService[Statistic]):
    """
    Service for caching statistics in the database.

    Bound to a single session: ``StatisticService(session)``. The caller owns the
    transaction (e.g. ``with db_service.use(StatisticService) as stats: ...``).
    """

    model = Statistic

    def __init__(self, session: Session) -> None:
        super().__init__(session)

    def cache_statistics(
        self,
        lang: str,
        year: int,
        articles: int,
        empty_views: int,
        not_empty_views: int,
        hash_count: int,
        total_views: int,
    ) -> None:
        """
        Cache statistics in the database.

        Parameters:
            lang: Language code.
            year: Year (0 for all-years summary).
            articles: Total number of articles.
            empty_views: Number of articles with zero views.
            not_empty_views: Number of articles with non-zero views.
            hash_count: Number of articles with special characters.
            total_views: Total view count.
        """
        data = {
            "lang": lang,
            "year": year,
            "articles": articles,
            "empty_views": empty_views,
            "not_empty_views": not_empty_views,
            "hash_count": hash_count,
            "total_views": total_views,
        }
        self.bulk_upsert_do_update(
            items=[data],
            index_elements=["lang", "year"],
            update_columns=[
                "articles",
                "empty_views",
                "not_empty_views",
                "hash_count",
                "total_views",
            ],
        )

        logger.debug("Cached statistics for %s/%s", lang, year)

    def get_cached_statistics(
        self,
        lang: str,
        year: int,
    ) -> dict[str, Any] | None:
        """
        Get cached statistics from the database.

        Parameters:
            lang: Language code.
            year: Year (0 for all-years summary).

        Returns:
            dict | None: Cached statistics or None if not found.
        """
        stmt = select(Statistic).where(Statistic.lang == lang, Statistic.year == year)
        result = self.session.execute(stmt).scalar_one_or_none()

        if result is None:
            return None

        return {
            "articles": result.articles,
            "empty_views": result.empty_views,
            "not_empty_views": result.not_empty_views,
            "hash_count": result.hash_count,
            "total_views": result.total_views,
        }

    def get_all_statistics_for_year(
        self,
        year: int,
    ) -> dict[str, dict[str, int]]:
        """
        Get cached statistics for all languages in a year.

        Parameters:
            year: Year (0 for all-years summary).

        Returns:
            dict[str, dict[str, int]]: Mapping of language code to statistics, sorted by total_views descending.
        """
        stmt = (
            select(Statistic)
            .where(Statistic.year == year)
            .order_by(Statistic.total_views.desc())
        )
        results = self.session.execute(stmt).scalars().all()

        return {
            stat.lang: {
                "articles": stat.articles,
                "empty_views": stat.empty_views,
                "not_empty_views": stat.not_empty_views,
                "hash_count": stat.hash_count,
                "total_views": stat.total_views,
            }
            for stat in results
        }


__all__ = [
    "StatisticService",
]
