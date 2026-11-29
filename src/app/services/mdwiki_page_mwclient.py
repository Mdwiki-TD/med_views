""" """

from __future__ import annotations

import logging

import mwclient
import mwclient.errors

from ..config import Config

logger = logging.getLogger(__name__)


class MwclientPage:
    def __init__(
        self,
        title: str,
        site_mw: mwclient.Site | None = None,
    ) -> None:
        """Initialize MwclientPage.

        Parameters:
            title: Wiki page title to operate on.
            site_mw: Optional pre-configured and logged-in mwclient.Site.
                Defaults to a new Site("www.mdwiki.org") with credentials
                from Config.
        """
        config = Config.get_instance()
        self.site_mw = site_mw or self._create_site(config)
        self.username = config.my_username
        self.password = config.mdwiki_pass

        if site_mw is None:
            try:
                self.site_mw.login(self.username, self.password)
            except mwclient.errors.LoginError as e:
                logger.error(f"Error logging in: {e}")

        self.page = self.site_mw.pages[title]

    @staticmethod
    def _create_site(config: Config) -> mwclient.Site:
        """Create a new mwclient.Site for MDWiki."""
        return mwclient.Site("www.mdwiki.org")

    def get_text(self):
        return self.page.text()

    def exists(self):
        return self.page.exists

    def save(self, newtext: str, summary: str) -> None:
        self.page.save(newtext, summary=summary)

    def create(self, newtext: str, summary: str) -> None:
        self.page.save(newtext, summary=summary)


__all__ = [
    "MwclientPage",
]
