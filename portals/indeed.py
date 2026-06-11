"""
portals/indeed.py - Indeed India job search and apply
"""

import logging
from urllib.parse import urlencode, quote_plus
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException

from core.base_portal import BasePortal
from core.models import Job
from core.browser import human_delay, slow_type, safe_click, close_popups

logger = logging.getLogger(__name__)


class IndeedPortal(BasePortal):
    portal_name = "Indeed"

    def login(self) -> bool:
        creds = self.config["portals"]["indeed"]
        email = creds.get("email", "")
        password = creds.get("password", "")

        logger.info("Indeed: Logging in...")
        self.driver.get("https://in.indeed.com/account/login")
        human_delay(3, 5)

        # Already logged in via Chrome profile
        if "indeed.com" in self.driver.current_url and "login" not in self.driver.current_url:
            logger.info("Indeed: ✅ Already logged in (Chrome profile session)")
            return True

        try:
            wait = WebDriverWait(self.driver, 15)

            # Enter email
            email_field = wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, '//input[@id="login-email-input" or @name="__email" or @type="email"]')
                )
            )
            slow_type(email_field, email)
            human_delay(0.5, 1)

            # Continue button
            try:
                continue_btn = self.driver.find_element(
                    By.XPATH, '//button[@id="login-submit-button" or contains(text(),"Continue")]'
                )
                safe_click(self.driver, continue_btn)
                human_delay(2, 3)
            except NoSuchElementException:
                pass

            # Password
            try:
                pwd_field = wait.until(
                    EC.presence_of_element_located(
                        (By.XPATH, '//input[@type="password" or @id="login-password-input"]')
                    )
                )
                slow_type(pwd_field, password)
                human_delay(0.5, 1)

                sign_in_btn = self.driver.find_element(
                    By.XPATH, '//button[@id="login-submit-button" or @type="submit"]'
                )
                safe_click(self.driver, sign_in_btn)
                human_delay(3, 5)
            except TimeoutException:
                # Indeed may use Google sign-in flow; handle checkpoint
                pass

            current_url = self.driver.current_url
            if "indeed.com" in current_url and "login" not in current_url:
                logger.info("Indeed: ✅ Logged in")
                return True

            # CAPTCHA or verification
            if "challenge" in current_url or "verify" in current_url:
                logger.warning("Indeed: ⚠️  Verification required. Complete it and press Enter.")
                input("    >> Press Enter after completing verification...")
                human_delay(2, 3)
                return True

            # Indeed sometimes auto-navigates to homepage even if login was successful
            logger.info(f"Indeed: Login status uncertain. URL: {self.driver.current_url}. Proceeding.")
            return True

        except Exception as e:
            logger.error(f"Indeed: Login error: {e}")
            return False

    def _build_search_url(self, keyword: str) -> str:
        location = self.search_cfg.get("location", "India")
        params = {
            "q": keyword,
            "l": location,
            "fromage": "7",      # past 7 days
            "sort": "date",
        }
        return "https://in.indeed.com/jobs?" + urlencode(params)

    def search_and_apply(self) -> None:
        keywords = self.search_cfg.get("keywords", [])

        for keyword in keywords:
            if self.applied_count >= self.max_apps:
                break

            url = self._build_search_url(keyword)
            logger.info(f"Indeed: Searching '{keyword}'...")
            self.driver.get(url)
            human_delay(3, 5)

            # Scroll to load
            self.driver.execute_script("window.scrollTo(0, 400);")
            human_delay(1, 2)

            job_cards = self.driver.find_elements(
                By.XPATH,
                '//div[contains(@class,"job_seen_beacon")]'
                '| //div[@data-testid="jobCard"]'
                '| //li[contains(@class,"css-5lfssm")]'
            )
            logger.info(f"Indeed: Found {len(job_cards)} jobs for '{keyword}'")

            for card in job_cards:
                if self.applied_count >= self.max_apps:
                    break

                try:
                    title, company, location_el, job_url = self._extract_card_info(card)

                    job = Job(
                        portal="Indeed",
                        title=title,
                        company=company,
                        location=location_el,
                        job_url=job_url,
                    )

                    if self.tracker.already_applied(job_url):
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    if self.is_blacklisted(title, company):
                        logger.info(f"    ⏭️ Blacklisted: {title}")
                        job.apply_status = "skipped"
                        self.tracker.add(job)
                        continue

                    # Click card to open job
                    safe_click(self.driver, card)
                    human_delay(2, 3)

                    success = self._apply_indeed()
                    job.apply_status = "applied" if success else "skipped"

                    if success:
                        self.applied_count += 1
                        logger.info(f"    ✅ Applied: {title} @ {company}")
                    else:
                        logger.info(f"    ⏭️ Skipped (no Easily Apply): {title}")

                    self.tracker.add(job)
                    human_delay(2, 4)

                except StaleElementReferenceException:
                    continue
                except Exception as e:
                    logger.error(f"    ❌ Indeed job error: {e}")
                    human_delay(1, 2)

    def _extract_card_info(self, card) -> tuple:
        title, company, location_el, job_url = "", "", "", ""
        try:
            title = card.find_element(
                By.XPATH, './/h2[contains(@class,"jobTitle")]//span | .//a[contains(@class,"jcs-JobTitle")]'
            ).text.strip()
        except NoSuchElementException:
            pass
        try:
            company = card.find_element(
                By.XPATH, './/span[@data-testid="company-name"] | .//div[contains(@class,"company")]'
            ).text.strip()
        except NoSuchElementException:
            pass
        try:
            location_el = card.find_element(
                By.XPATH, './/div[@data-testid="text-location"] | .//div[contains(@class,"location")]'
            ).text.strip()
        except NoSuchElementException:
            pass
        try:
            link = card.find_element(By.XPATH, './/a[@data-jk or contains(@class,"jcs-JobTitle")]')
            job_url = link.get_attribute("href") or ""
        except NoSuchElementException:
            pass
        return title, company, location_el, job_url

    def _apply_indeed(self) -> bool:
        """Looks for 'Easily Apply' and applies. Returns True if applied."""
        wait = WebDriverWait(self.driver, 8)

        try:
            # Look for "Easily Apply" badge or button in the right panel
            apply_btn = None
            for sel in [
                '//button[@id="indeedApplyButton"]',
                '//span[contains(@class,"indeed-apply-button")]',
                '//button[contains(text(),"Apply now")]',
                '//button[contains(@aria-label,"Apply")]',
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

            # Handle Indeed's apply form (multi-step)
            for step in range(8):
                human_delay(1.5, 2.5)

                # Check for success
                for sel in [
                    '//*[contains(text(),"application was submitted")]',
                    '//*[contains(text(),"Application submitted")]',
                    '//*[contains(text(),"successfully applied")]',
                ]:
                    try:
                        self.driver.find_element(By.XPATH, sel)
                        return True
                    except NoSuchElementException:
                        pass

                # Fill phone if empty
                for field in self.driver.find_elements(By.XPATH, '//input[@type="tel"]'):
                    if field.is_displayed() and not field.get_attribute("value"):
                        field.send_keys(self.profile.get("phone", ""))
                        human_delay(0.3, 0.5)

                # Continue/Next/Submit button
                next_btn = None
                for sel in [
                    '//button[@type="submit"]',
                    '//button[contains(text(),"Continue")]',
                    '//button[contains(text(),"Submit")]',
                    '//button[contains(text(),"Next")]',
                ]:
                    try:
                        btn = self.driver.find_element(By.XPATH, sel)
                        if btn.is_displayed() and btn.is_enabled():
                            next_btn = btn
                            break
                    except NoSuchElementException:
                        pass

                if next_btn:
                    btn_text = next_btn.text.strip()
                    safe_click(self.driver, next_btn)
                    human_delay(1.5, 2.5)
                    if "Submit" in btn_text:
                        human_delay(2, 3)
                        return True
                else:
                    break

            return False

        except Exception as e:
            logger.debug(f"Indeed apply error: {e}")
            return False
