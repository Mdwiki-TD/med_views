"""

NOT USED YET, PLANNED TO REPLACE mw_views.py

Pageviews API client for fetching article view statistics from Wikimedia.

Based on: https://github.com/Mdwiki-TD/mdwiki-python-files/blob/main/src/pybot/md_core_helps/apis/mw_views.py

Public API (the only two entry points):
    - PageviewsClient.fetch_article_views(project, article, ...)   -> one article
    - PageviewsClient.fetch_articles_views(project, articles, ...) -> many articles

Everything else is a private helper with a single responsibility:
    _resolve_range  -> decide the date range
    _build_url      -> build the API URL
    _fetch_items    -> perform the HTTP request and return raw items
    _aggregate      -> turn raw items into {'all': ..., '2024': ...}
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote

from .http_client import ApiRequestError, HttpClient

logger = logging.getLogger(__name__)

default_user_agent: str = "himo bot/1.0 (https://himo.toolforge.org/; tools.himo@toolforge.org)"

ENDPOINT = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"
MIN_YEAR = 2015
DEFAULT_RANGE_DAYS = 30


def parse_date(stringdate: str) -> datetime:
    """Parse a date string in YYYYMMDD format."""
    return datetime.strptime(stringdate.ljust(10, "0"), "%Y%m%d%H")


def format_date(d: datetime) -> str:
    """Format a datetime object to YYYYMMDDHH string."""
    return d.strftime("%Y%m%d%H")


class PageviewsClient:
    """Client for fetching page view statistics from Wikimedia API."""

    def __init__(
        self,
        user_agent: str = "",
        parallelism: int = 10,
    ) -> None:
        """
        Create a PageviewsClient.

        Args:
            user_agent: User-Agent string for HTTP requests
            parallelism: Reserved for concurrent requests (currently sequential)
        """
        self.headers = {"User-Agent": user_agent or default_user_agent}
        self.parallelism = parallelism or 10
        self.http_client = HttpClient()

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def fetch_article_views(
        self,
        project: str,
        article: str,
        access: str = "all-access",
        agent: str = "all-agents",
        granularity: str = "daily",
        start: str | date | None = None,
        end: str | date | None = None,
    ) -> dict[str, int]:
        """
        Get pageview counts for a single article, aggregated by year.

        Args:
            project: Wikimedia project (e.g., 'en.wikipedia')
            article: Article title
            access: desktop, mobile-web, mobile-app, or all-access
            agent: spider, user, bot, or all-agents
            granularity: 'daily' or 'monthly'
            start: Start date (YYYYMMDD string or date object)
            end: End date (YYYYMMDD string or date object)

        Returns:
            {'all': total_views, '2024': year_views, ...}
        """
        start_dt, end_dt = self._resolve_range(start, end)
        url = self._build_url(project, article, access, agent, granularity, start_dt, end_dt)
        items = self._fetch_items(url)
        return self._aggregate(items)

    def fetch_articles_views(
        self,
        project: str,
        articles: list[str],
        **kwargs,
    ) -> dict[str, dict[str, int]]:
        """
        Get pageview counts for several articles, aggregated by year.

        Args:
            project: Wikimedia project (e.g., 'en.wikipedia')
            articles: List of article titles
            **kwargs: Same options as fetch_article_views

        Returns:
            {article: {'all': total_views, '2024': year_views, ...}}
        """
        time_start = time.time()

        result = {
            article.replace("_", " "): self.fetch_article_views(project, article, **kwargs) for article in articles
        }

        logger.info("Fetched pageviews for %d articles in %.2f sec", len(articles), time.time() - time_start)
        return result

    # ------------------------------------------------------------------
    # Private helpers (one responsibility each)
    # ------------------------------------------------------------------

    @staticmethod
    def _to_datetime(value: str | date) -> datetime:
        """Normalize a YYYYMMDD string or date/datetime object to a datetime."""
        if isinstance(value, str):
            return parse_date(value)
        return datetime(value.year, value.month, value.day, getattr(value, "hour", 0))

    def _resolve_range(
        self,
        start: str | date | None,
        end: str | date | None,
    ) -> tuple[datetime, datetime]:
        """Return (start, end) datetimes, applying defaults when missing."""
        end_dt = self._to_datetime(end or (date.today() - timedelta(days=1)))
        start_dt = self._to_datetime(start) if start else end_dt - timedelta(days=DEFAULT_RANGE_DAYS)
        return start_dt, end_dt

    @staticmethod
    def _build_url(
        project: str,
        article: str,
        access: str,
        agent: str,
        granularity: str,
        start: datetime,
        end: datetime,
    ) -> str:
        """Build the per-article pageviews URL."""
        project = "be-tarask.wikipedia" if project == "be-x-old.wikipedia" else project
        title = quote(article.replace(" ", "_"), safe="")
        return "/".join([ENDPOINT, project, access, agent, title, granularity, format_date(start), format_date(end)])

    def _fetch_items(self, url: str) -> list[dict]:
        """Request the URL and return the raw 'items' list (empty on any failure)."""
        try:
            response = self.http_client.request_with_retry(url, params={})
        except ApiRequestError as e:
            logger.error("Connection error: %s", e)
            return []

        if "items" not in response:
            detail = response.get("detail") or response.get("error")
            logger.warning("Pageviews API returned no data: %s", detail)
            return []

        return response["items"]

    @staticmethod
    def _aggregate(items: list[dict]) -> dict[str, int]:
        """
        Sum views per year and overall.

        Years before MIN_YEAR and years with zero views are dropped;
        the 'all' total is always kept.
        """
        per_year: dict[str, int] = {}
        for item in items:
            year = item["timestamp"][:4]
            per_year[year] = per_year.get(year, 0) + item["views"]

        result = {y: v for y, v in per_year.items() if int(y) >= MIN_YEAR and v > 0}
        result["all"] = sum(per_year.values())
        return dict(sorted(result.items()))


__all__ = [
    "PageviewsClient",
    "parse_date",
    "format_date",
]
