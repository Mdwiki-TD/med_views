"""
Aggregation service for computing and caching derived data (corrected).

Uses CRUDService for dialect-agnostic bulk upsert of cached data.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from ..models import Statistic
from .crud_service import CRUDService
from .database_service import DatabaseService

logger = logging.getLogger(__name__)


class StatisticCRUD(CRUDService[Statistic]):
    """CRUD operations bound to the Statistic model."""

    model = Statistic


class StatisticService:
    """
    Service for computing and caching aggregated data.

    Provides methods for computing statistics, and caching them in the database.
    Delegates to CRUDService for bulk upsert operations.
    """

    model = Statistic

    def __init__(self, db_service: DatabaseService | None = None) -> None:
        """
        Initialize the aggregation service.

        Parameters:
            db_service: Database service instance. If None, uses singleton.
        """
        self.db_service = db_service or DatabaseService.get_instance()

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

        with self.db_service.get_session() as session:
            statistic_crud = StatisticCRUD(session)

            data = {
                "lang": lang,
                "year": year,
                "articles": articles,
                "empty_views": empty_views,
                "not_empty_views": not_empty_views,
                "hash_count": hash_count,
                "total_views": total_views,
            }
            statistic_crud.bulk_upsert_do_update(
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
        with self.db_service.get_session() as session:
            stmt = select(Statistic).where(Statistic.lang == lang, Statistic.year == year)
            result = session.execute(stmt).scalar_one_or_none()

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
        with self.db_service.get_session() as session:
            stmt = select(Statistic).where(Statistic.year == year).order_by(Statistic.total_views.desc())
            results = session.execute(stmt).scalars().all()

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
