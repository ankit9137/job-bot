"""
core/base_portal.py - Abstract base class for all job portals
"""

import logging
from abc import ABC, abstractmethod
from core.models import Job, JobTracker
from core.browser import human_delay, close_popups

logger = logging.getLogger(__name__)


class BasePortal(ABC):
    """
    All portal scrapers inherit from this.
    Subclasses must implement: login(), search_jobs(), apply_to_job()
    """

    portal_name: str = "Unknown"

    def __init__(self, driver, config: dict, tracker: JobTracker):
        self.driver = driver
        self.config = config
        self.tracker = tracker
        self.profile = config.get("profile", {})
        self.search_cfg = config.get("search", {})
        self.portal_cfg = config.get("portals", {}).get(self.portal_name.lower(), {})
        self.max_apps = self.search_cfg.get("max_per_portal", 15)
        self.blacklisted_companies = [
            c.lower() for c in self.search_cfg.get("blacklisted_companies", []) if c
        ]
        self.blacklisted_keywords = [
            k.lower() for k in self.search_cfg.get("blacklisted_keywords", []) if k
        ]
        self.applied_count = 0

    def is_blacklisted(self, title: str, company: str) -> bool:
        """Returns True if this job should be skipped."""
        title_l = title.lower()
        company_l = company.lower()
        for bk in self.blacklisted_keywords:
            if bk in title_l:
                return True
        for bc in self.blacklisted_companies:
            if bc and bc in company_l:
                return True
        return False

    @abstractmethod
    def login(self) -> bool:
        """Log into the portal. Return True if successful."""
        pass

    @abstractmethod
    def search_and_apply(self) -> None:
        """
        Main loop: search for jobs matching config keywords,
        apply to each one, update tracker.
        """
        pass

    def run(self) -> None:
        """Entry point called by main.py for each portal."""
        portal_cfg = self.config.get("portals", {}).get(self.portal_name.lower(), {})
        if not portal_cfg.get("enabled", False):
            logger.info(f"⏭️  {self.portal_name}: disabled in config, skipping.")
            return

        logger.info(f"\n{'='*60}")
        logger.info(f"  🌐  {self.portal_name.upper()}")
        logger.info(f"{'='*60}")

        logged_in = self.login()
        if not logged_in:
            logger.error(f"❌ {self.portal_name}: Login failed. Skipping portal.")
            return

        self.search_and_apply()
        logger.info(f"✅ {self.portal_name}: Done. Applied to {self.applied_count} jobs.")
