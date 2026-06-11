"""
portals/naukri.py - Naukri.com job search and apply
"""

import logging
import time
from urllib.parse import quote_plus
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException

from core.base_portal import BasePortal
from core.models import Job
from core.browser import human_delay, slow_type, safe_click, close_popups

logger = logging.getLogger(__name__)


class NaukriPortal(BasePortal):
    portal_name = "Naukri"

    def login(self) -> bool:
        creds = self.config["portals"]["naukri"]
        email = creds.get("email", "")
        password = creds.get("password", "")

        logger.info("Naukri: Logging in...")
        self.driver.get("https://www.naukri.com/nlogin/login")
        human_delay(3, 5)

        # Already logged in via Chrome profile
        if "naukri.com" in self.driver.current_url and "login" not in self.driver.current_url:
            logger.info("Naukri: ✅ Already logged in (Chrome profile session)")
            return True

        try:
            wait = WebDriverWait(self.driver, 20)

            # Close login popup if present
            try:
                email_field = wait.until(
                    EC.presence_of_element_located(
                        (By.XPATH, '//input[@placeholder="Enter your active Email ID / Username"]'
                         '| //input[@type="email" and contains(@class,"nI-gNb")]'
                         '| //input[@id="usernameField"]')
                    )
                )
                slow_type(email_field, email)
                human_delay(0.5, 1)
            except TimeoutException:
                # Try the floating login panel
                try:
                    email_field = wait.until(
                        EC.presence_of_element_located(
                            (By.XPATH, '//input[@type="text" and @placeholder]')
                        )
                    )
                    slow_type(email_field, email)
                    human_delay(0.5, 1)
                except Exception:
                    logger.error("Naukri: Email field not found")
                    return False

            # Password
            try:
                pwd_field = self.driver.find_element(
                    By.XPATH,
                    '//input[@type="password"]'
                )
                slow_type(pwd_field, password)
                human_delay(0.5, 1)
            except NoSuchElementException:
                logger.error("Naukri: Password field not found")
                return False

            # Login button
            try:
                login_btn = self.driver.find_element(
                    By.XPATH,
                    '//button[contains(text(),"Login") or @type="submit"]'
                )
                safe_click(self.driver, login_btn)
                human_delay(3, 5)
            except NoSuchElementException:
                logger.error("Naukri: Login button not found")
                return False

            # Verify login
            current_url = self.driver.current_url
            if "naukri.com" in current_url and "login" not in current_url:
                logger.info("Naukri: ✅ Logged in")
                return True

            # Check for OTP or captcha
            if "verify" in current_url.lower() or "otp" in current_url.lower():
                logger.warning("Naukri: ⚠️  OTP/Verification required. Complete it and press Enter.")
                input("    >> Press Enter after completing verification...")
                return True

            # Sometimes Naukri stays on same page but updates the header
            try:
                self.driver.find_element(By.XPATH, '//div[contains(@class,"nI-gNb-drawer__icon")]')
                logger.info("Naukri: ✅ Logged in (header check)")
                return True
            except NoSuchElementException:
                pass

            logger.warning(f"Naukri: Login uncertain. URL: {self.driver.current_url}. Proceeding anyway...")
            return True

        except Exception as e:
            current = self.driver.current_url
            if "naukri.com" in current and "login" not in current:
                logger.info("Naukri: ✅ Already logged in (redirect detected)")
                return True
            logger.error(f"Naukri: Login error: {e}")
            return False

    def _build_search_url(self, keyword: str) -> str:
        location = self.search_cfg.get("location", "Noida")
        exp_min = self.search_cfg.get("experience_min", 0)
        exp_max = self.search_cfg.get("experience_max", 10)
        kw_slug = quote_plus(keyword.lower().replace(" ", "-"))
        loc_slug = quote_plus(location.lower().replace(" ", "-"))
        return (
            f"https://www.naukri.com/{kw_slug}-jobs-in-{loc_slug}"
            f"?experienceList={exp_min}%2C{exp_max}"
            f"&jobAge=7"
        )

    def search_and_apply(self) -> None:
        keywords = self.search_cfg.get("keywords", [])

        for keyword in keywords:
            if self.applied_count >= self.max_apps:
                break

            url = self._build_search_url(keyword)
            logger.info(f"Naukri: Searching '{keyword}'...")
            self.driver.get(url)
            human_delay(3, 5)

            # Scroll to load results
            for _ in range(3):
                self.driver.execute_script("window.scrollBy(0, 500);")
                human_delay(0.5, 1)

            # Find job cards
            cards = self.driver.find_elements(
                By.XPATH,
                '//article[contains(@class,"jobTuple")]'
                '| //div[contains(@class,"srp-jobtuple-wrapper")]'
                '| //div[contains(@class,"job-listing-card")]'
            )
            logger.info(f"Naukri: Found {len(cards)} jobs for '{keyword}'")

            for card in cards:
                if self.applied_count >= self.max_apps:
                    break

                try:
                    # Get job info from card
                    try:
                        title = card.find_element(
                            By.XPATH, './/a[contains(@class,"title") or contains(@class,"jobTitle")]'
                        ).text.strip()
                    except NoSuchElementException:
                        title = ""

                    try:
                        company = card.find_element(
                            By.XPATH, './/a[contains(@class,"comp-name") or contains(@class,"companyName")]'
                        ).text.strip()
                    except NoSuchElementException:
                        company = ""

                    try:
                        location_el = card.find_element(
                            By.XPATH, './/li[contains(@class,"location") or contains(@class,"loc")]'
                        ).text.strip()
                    except NoSuchElementException:
                        location_el = ""

                    try:
                        job_link = card.find_element(
                            By.XPATH, './/a[contains(@class,"title") or contains(@href,"naukri.com")]'
                        ).get_attribute("href")
                    except NoSuchElementException:
                        job_link = ""

                    job = Job(
                        portal="Naukri",
                        title=title,
                        company=company,
                        location=location_el,
                        job_url=job_link,
                    )

                    if self.tracker.already_applied(job_link):
                        logger.info(f"    ⏭️ Already applied: {title}")
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    if self.is_blacklisted(title, company):
                        logger.info(f"    ⏭️ Blacklisted: {title} @ {company}")
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    if not job_link:
                        continue

                    # Open job in new tab
                    self.driver.execute_script(f"window.open('{job_link}', '_blank');")
                    self.driver.switch_to.window(self.driver.window_handles[-1])
                    human_delay(2, 4)

                    # Apply
                    success = self._apply_on_page(job)
                    job.apply_status = "applied" if success else "failed"

                    if success:
                        self.applied_count += 1
                        logger.info(f"    ✅ Applied: {title} @ {company}")
                    else:
                        logger.info(f"    ❌ Failed: {title} @ {company}")

                    self.tracker.add(job)

                    # Close tab, go back to search
                    self.driver.close()
                    self.driver.switch_to.window(self.driver.window_handles[0])
                    human_delay(2, 4)

                except StaleElementReferenceException:
                    continue
                except Exception as e:
                    logger.error(f"    ❌ Naukri job error: {e}")
                    # Close any extra tabs
                    while len(self.driver.window_handles) > 1:
                        self.driver.switch_to.window(self.driver.window_handles[-1])
                        self.driver.close()
                    self.driver.switch_to.window(self.driver.window_handles[0])
                    human_delay(1, 2)

    def _apply_on_page(self, job: Job) -> bool:
        """Clicks Apply on a Naukri job page and handles the form."""
        wait = WebDriverWait(self.driver, 10)

        try:
            apply_btn = None
            for sel in [
                '//button[contains(text(),"Apply")]',
                '//a[contains(text(),"Apply")]',
                '//button[contains(@class,"apply-button")]',
                '//div[contains(@class,"apply-button")]',
            ]:
                try:
                    apply_btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    break
                except TimeoutException:
                    pass

            if not apply_btn:
                return False

            apply_text = apply_btn.text.strip().lower()
            if "applied" in apply_text:
                return False

            safe_click(self.driver, apply_btn)
            human_delay(2, 3)

            # Handle "Apply with existing resume" popup
            try:
                apply_existing = self.driver.find_element(
                    By.XPATH,
                    '//button[contains(text(),"Apply with existing")]'
                    '| //span[contains(text(),"Apply with existing")]'
                )
                safe_click(self.driver, apply_existing)
                human_delay(2, 3)
            except NoSuchElementException:
                pass

            # Check for success
            for sel in [
                '//*[contains(text(),"successfully applied")]',
                '//*[contains(text(),"Application sent")]',
                '//*[contains(text(),"You have applied")]',
            ]:
                try:
                    self.driver.find_element(By.XPATH, sel)
                    return True
                except NoSuchElementException:
                    pass

            # If a chatbot/form opens, try to submit it
            try:
                submit_btn = self.driver.find_element(
                    By.XPATH, '//button[contains(text(),"Submit") or contains(text(),"Send")]'
                )
                if submit_btn.is_displayed():
                    safe_click(self.driver, submit_btn)
                    human_delay(2, 3)
                    return True
            except NoSuchElementException:
                pass

            return True  # Assume success if no error was shown

        except Exception as e:
            logger.debug(f"Naukri apply page error: {e}")
            return False
