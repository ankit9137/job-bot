"""
portals/timesjobs.py - TimesJobs job search and apply
"""

import logging
from urllib.parse import urlencode
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException

from core.base_portal import BasePortal
from core.models import Job
from core.browser import human_delay, slow_type, safe_click

logger = logging.getLogger(__name__)


class TimesJobsPortal(BasePortal):
    portal_name = "TimesJobs"

    def login(self) -> bool:
        creds = self.config["portals"]["timesjobs"]
        email = creds.get("email", "")
        password = creds.get("password", "")

        logger.info("TimesJobs: Logging in...")
        self.driver.get("https://www.timesjobs.com/candidate/candidate-login.html")
        human_delay(3, 5)

        # Already logged in via Chrome profile
        if "timesjobs.com" in self.driver.current_url and "login" not in self.driver.current_url.lower():
            logger.info("TimesJobs: ✅ Already logged in (Chrome profile session)")
            return True

        try:
            wait = WebDriverWait(self.driver, 15)

            email_field = wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, '//input[@type="email" or @name="emailAddress" or @id="emailAddress"]')
                )
            )
            slow_type(email_field, email)
            human_delay(0.5, 1)

            pwd_field = self.driver.find_element(
                By.XPATH, '//input[@type="password" or @name="password"]'
            )
            slow_type(pwd_field, password)
            human_delay(0.5, 1)

            login_btn = self.driver.find_element(
                By.XPATH, '//input[@type="submit"] | //button[@type="submit"]'
            )
            safe_click(self.driver, login_btn)
            human_delay(3, 5)

            if "timesjobs.com" in self.driver.current_url and "login" not in self.driver.current_url.lower():
                logger.info("TimesJobs: ✅ Logged in")
                return True

            logger.info(f"TimesJobs: Login uncertain. Proceeding. URL: {self.driver.current_url}")
            return True

        except Exception as e:
            logger.error(f"TimesJobs: Login error: {e}")
            return False

    def _build_search_url(self, keyword: str) -> str:
        location = self.search_cfg.get("location", "India")
        exp_min = self.search_cfg.get("experience_min", 0)
        exp_max = self.search_cfg.get("experience_max", 10)
        params = {
            "searchType": "personalizedSearch",
            "from": "submit",
            "txtKeywords": keyword,
            "txtLocation": location,
            "cboWorkExp1": str(exp_min),
            "cboWorkExp2": str(exp_max),
            "postWeek": "7",
        }
        return "https://www.timesjobs.com/candidate/job-search.html?" + urlencode(params)

    def search_and_apply(self) -> None:
        keywords = self.search_cfg.get("keywords", [])

        for keyword in keywords:
            if self.applied_count >= self.max_apps:
                break

            url = self._build_search_url(keyword)
            logger.info(f"TimesJobs: Searching '{keyword}'...")
            self.driver.get(url)
            human_delay(3, 5)

            self.driver.execute_script("window.scrollTo(0, 400);")
            human_delay(1, 2)

            cards = self.driver.find_elements(
                By.XPATH,
                '//li[contains(@class,"clearfix") and .//h2]'
                '| //div[contains(@class,"jobTupleHeader")]//ancestor::li'
                '| //li[@data-job-id]'
            )
            logger.info(f"TimesJobs: Found {len(cards)} jobs for '{keyword}'")

            for card in cards:
                if self.applied_count >= self.max_apps:
                    break

                try:
                    try:
                        title = card.find_element(By.XPATH, './/h2//a | .//h3//a').text.strip()
                    except NoSuchElementException:
                        title = ""

                    try:
                        company = card.find_element(
                            By.XPATH, './/h3[contains(@class,"joblist-comp-name")] | .//span[contains(@class,"comp-name")]'
                        ).text.strip()
                    except NoSuchElementException:
                        company = ""

                    try:
                        job_link = card.find_element(By.XPATH, './/h2//a | .//a[contains(@href,"timesjobs")]').get_attribute("href") or ""
                    except NoSuchElementException:
                        job_link = ""

                    job = Job(
                        portal="TimesJobs",
                        title=title,
                        company=company,
                        job_url=job_link,
                    )

                    if self.tracker.already_applied(job_link):
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    if self.is_blacklisted(title, company):
                        logger.info(f"    ⏭️ Blacklisted: {title}")
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    if not job_link:
                        continue

                    self.driver.execute_script(f"window.open('{job_link}', '_blank');")
                    self.driver.switch_to.window(self.driver.window_handles[-1])
                    human_delay(2, 4)

                    success = self._apply_on_page()
                    job.apply_status = "applied" if success else "failed"

                    if success:
                        self.applied_count += 1
                        logger.info(f"    ✅ Applied: {title} @ {company}")

                    self.tracker.add(job)

                    self.driver.close()
                    self.driver.switch_to.window(self.driver.window_handles[0])
                    human_delay(2, 4)

                except StaleElementReferenceException:
                    continue
                except Exception as e:
                    logger.error(f"    ❌ TimesJobs job error: {e}")
                    while len(self.driver.window_handles) > 1:
                        self.driver.switch_to.window(self.driver.window_handles[-1])
                        self.driver.close()
                    self.driver.switch_to.window(self.driver.window_handles[0])

    def _apply_on_page(self) -> bool:
        wait = WebDriverWait(self.driver, 10)
        try:
            for sel in [
                '//button[contains(text(),"Apply")]',
                '//a[contains(text(),"Apply")]',
                '//input[@value="Apply"]',
            ]:
                try:
                    btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    if "applied" not in btn.text.lower() and "already" not in btn.text.lower():
                        safe_click(self.driver, btn)
                        human_delay(2, 3)
                        try:
                            confirm = self.driver.find_element(
                                By.XPATH, '//button[contains(text(),"Apply") and contains(@class,"modal")]'
                            )
                            safe_click(self.driver, confirm)
                            human_delay(2, 3)
                        except NoSuchElementException:
                            pass
                        return True
                except TimeoutException:
                    pass
            return False
        except Exception as e:
            logger.debug(f"TimesJobs apply error: {e}")
            return False
