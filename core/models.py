"""
core/models.py - Job data model and CSV output writer
"""

import csv
import os
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class Job:
    portal: str = ""
    title: str = ""
    company: str = ""
    location: str = ""
    experience: str = ""
    salary: str = ""
    posted_date: str = ""
    job_url: str = ""
    applied: bool = False
    apply_status: str = "pending"   # pending | applied | skipped | failed
    scraped_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))


class JobTracker:
    """Tracks all jobs found across portals and writes to CSV."""

    def __init__(self, csv_path: str = "outputs/jobs_found.csv"):
        self.csv_path = csv_path
        self.jobs: list[Job] = []
        self._applied_urls: set = set()
        os.makedirs(os.path.dirname(csv_path) if os.path.dirname(csv_path) else ".", exist_ok=True)

        # Load previously applied URLs to avoid re-applying
        if os.path.exists(csv_path):
            try:
                with open(csv_path, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get("apply_status") == "applied" and row.get("job_url"):
                            self._applied_urls.add(row["job_url"])
                logger.info(f"📋 Loaded {len(self._applied_urls)} previously applied jobs from CSV")
            except Exception as e:
                logger.warning(f"Could not load previous CSV: {e}")

    def already_applied(self, url: str) -> bool:
        return url in self._applied_urls

    def add(self, job: Job):
        self.jobs.append(job)
        if job.apply_status == "applied" and job.job_url:
            self._applied_urls.add(job.job_url)

    def save(self):
        """Appends new jobs to CSV (preserves existing rows)."""
        if not self.jobs:
            return

        file_exists = os.path.exists(self.csv_path)
        fields = list(Job.__dataclass_fields__.keys())

        try:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                if not file_exists:
                    writer.writeheader()
                for job in self.jobs:
                    writer.writerow(asdict(job))
            logger.info(f"💾 Saved {len(self.jobs)} job records to {self.csv_path}")
        except Exception as e:
            logger.error(f"❌ Failed to save CSV: {e}")

    def summary(self) -> dict:
        portals = {}
        for job in self.jobs:
            p = job.portal
            if p not in portals:
                portals[p] = {"found": 0, "applied": 0, "skipped": 0, "failed": 0}
            portals[p]["found"] += 1
            if job.apply_status == "applied":
                portals[p]["applied"] += 1
            elif job.apply_status == "skipped":
                portals[p]["skipped"] += 1
            elif job.apply_status == "failed":
                portals[p]["failed"] += 1
        return portals
