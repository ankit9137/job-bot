"""
portals/foundit.py - Foundit (formerly Monster India) job search and apply
"""

import logging
from urllib.parse import urlencode
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException

from core.base_portal import BasePortal
from core.models import Job
from core.browser import human_delay, slow_type, safe_click, close_popups

logger = logging.getLogger(__name__)


class FounditPortal(BasePortal):
    portal_name = "Foundit"

    def login(self) -> bool:
        creds = self.config["portals"]["foundit"]
        email = creds.get("email", "")
        password = creds.get("password", "")

        logger.info("Foundit: Logging in...")
        self.driver.get("https://www.foundit.in/login")
        human_delay(3, 5)

        # Already logged in via Chrome profile
        if "foundit.in" in self.driver.current_url and "login" not in self.driver.current_url:
            logger.info("Foundit: ✅ Already logged in (Chrome profile session)")
            return True

        try:
            wait = WebDriverWait(self.driver, 15)

            email_field = wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, '//input[@type="email" or @name="email" or @placeholder[contains(.,"email")]]')
                )
            )
            slow_type(email_field, email)
            human_delay(0.5, 1)

            pwd_field = self.driver.find_element(By.XPATH, '//input[@type="password"]')
            slow_type(pwd_field, password)
            human_delay(0.5, 1)

            login_btn = self.driver.find_element(
                By.XPATH, '//button[@type="submit" or contains(text(),"Login") or contains(text(),"Sign In")]'
            )
            safe_click(self.driver, login_btn)
            human_delay(3, 5)

            if "foundit.in" in self.driver.current_url and "login" not in self.driver.current_url:
                logger.info("Foundit: ✅ Logged in")
                return True

            # OTP check
            if "otp" in self.driver.current_url.lower() or "verify" in self.driver.current_url.lower():
                logger.warning("Foundit: ⚠️  OTP required. Complete it and press Enter.")
                input("    >> Press Enter after completing OTP...")
                return True

            logger.info(f"Foundit: Login uncertain. Proceeding. URL: {self.driver.current_url}")
            return True

        except Exception as e:
            logger.error(f"Foundit: Login error: {e}")
            return False

    def _build_search_url(self, keyword: str) -> str:
        location = self.search_cfg.get("location", "India")
        exp_min = self.search_cfg.get("experience_min", 0)
        exp_max = self.search_cfg.get("experience_max", 10)
        params = {
            "query": keyword,
            "locations": location,
            "experienceRanges": f"{exp_min}~{exp_max}",
            "sort": "recency",
        }
        return "https://www.foundit.in/srp/results?" + urlencode(params)

    def search_and_apply(self) -> None:
        keywords = self.search_cfg.get("keywords", [])

        for keyword in keywords:
            if self.applied_count >= self.max_apps:
                break

            url = self._build_search_url(keyword)
            logger.info(f"Foundit: Searching '{keyword}'...")
            self.driver.get(url)
            human_delay(3, 5)

            self.driver.execute_script("window.scrollTo(0, 400);")
            human_delay(1, 2)

            cards = self.driver.find_elements(
                By.XPATH,
                '//div[contains(@class,"srpResultCard")]'
                '| //div[contains(@class,"job-card")]'
                '| //article[contains(@class,"card")]'
            )
            logger.info(f"Foundit: Found {len(cards)} jobs for '{keyword}'")

            for card in cards:
                if self.applied_count >= self.max_apps:
                    break

                try:
                    try:
                        title = card.find_element(
                            By.XPATH, './/a[contains(@class,"title")] | .//h3 | .//h2'
                        ).text.strip()
                    except NoSuchElementException:
                        title = ""

                    try:
                        company = card.find_element(
                            By.XPATH, './/span[contains(@class,"company")] | .//p[contains(@class,"company")]'
                        ).text.strip()
                    except NoSuchElementException:
                        company = ""

                    try:
                        location_el = card.find_element(
                            By.XPATH, './/span[contains(@class,"location")] | .//div[contains(@class,"location")]'
                        ).text.strip()
                    except NoSuchElementException:
                        location_el = ""

                    try:
                        job_link = card.find_element(By.XPATH, './/a').get_attribute("href") or ""
                    except NoSuchElementException:
                        job_link = ""

                    job = Job(
                        portal="Foundit",
                        title=title,
                        company=company,
                        location=location_el,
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

                    # Open in new tab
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
                    logger.error(f"    ❌ Foundit job error: {e}")
                    while len(self.driver.window_handles) > 1:
                        self.driver.switch_to.window(self.driver.window_handles[-1])
                        self.driver.close()
                    self.driver.switch_to.window(self.driver.window_handles[0])

    def _apply_on_page(self) -> bool:
        wait = WebDriverWait(self.driver, 10)
        try:
            apply_btn = None
            for sel in [
                '//button[contains(text(),"Apply")]',
                '//a[contains(text(),"Apply")]',
                '//button[contains(@class,"apply")]',
            ]:
                try:
                    apply_btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    break
                except TimeoutException:
                    pass

            if not apply_btn:
                return False

            if "applied" in apply_btn.text.lower():
                return False

            safe_click(self.driver, apply_btn)
            human_delay(2, 3)

            # Handle popup apply
            try:
                confirm_btn = self.driver.find_element(
                    By.XPATH,
                    '//button[contains(text(),"Apply") and contains(@class,"modal")]'
                    '| //button[contains(text(),"Apply with profile")]'
                )
                safe_click(self.driver, confirm_btn)
                human_delay(2, 3)
            except NoSuchElementException:
                pass

            for sel in [
                '//*[contains(text(),"successfully applied")]',
                '//*[contains(text(),"Application submitted")]',
            ]:
                try:
                    self.driver.find_element(By.XPATH, sel)
                    return True
                except NoSuchElementException:
                    pass

            return True  # Assume success

        except Exception as e:
            logger.debug(f"Foundit apply error: {e}")
            return False
