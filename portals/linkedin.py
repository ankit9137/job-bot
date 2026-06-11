"""
portals/linkedin.py - LinkedIn job search + Easy Apply + posting
"""

import logging
import time
from urllib.parse import urlencode
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException,
    ElementClickInterceptedException, StaleElementReferenceException
)

from core.base_portal import BasePortal
from core.models import Job
from core.browser import human_delay, slow_type, safe_click, close_popups

logger = logging.getLogger(__name__)

DATE_MAP = {
    "past_24h": "r86400",
    "past_week": "r604800",
    "past_month": "r2592000",
    "any_time": "",
}


class LinkedInPortal(BasePortal):
    portal_name = "LinkedIn"

    def login(self) -> bool:
        creds = self.config["portals"]["linkedin"]
        email = creds.get("email", "")
        password = creds.get("password", "")

        logger.info("LinkedIn: Logging in...")
        self.driver.get("https://www.linkedin.com/login")
        human_delay(2, 4)

        # Chrome profile with active session — login page redirects straight to feed
        current = self.driver.current_url
        if "feed" in current or "mynetwork" in current or "jobs" in current:
            logger.info("LinkedIn: ✅ Already logged in (Chrome profile session)")
            return True

        try:
            wait = WebDriverWait(self.driver, 15)
            email_field = wait.until(EC.presence_of_element_located((By.ID, "username")))
            slow_type(email_field, email)
            human_delay(0.5, 1.0)

            pwd_field = self.driver.find_element(By.ID, "password")
            slow_type(pwd_field, password)
            human_delay(0.5, 1.0)

            self.driver.find_element(By.XPATH, '//button[@type="submit"]').click()
            human_delay(3, 5)

            url = self.driver.current_url
            if "feed" in url or "mynetwork" in url:
                logger.info("LinkedIn: ✅ Logged in")
                return True

            if "checkpoint" in url or "challenge" in url:
                logger.warning("LinkedIn: ⚠️  Verification required. Complete it in the browser, then press Enter.")
                input("    >> Press Enter after completing verification...")
                human_delay(2, 4)
                return "feed" in self.driver.current_url

            logger.error(f"LinkedIn: Login failed. URL: {self.driver.current_url}")
            return False

        except Exception as e:
            # Could be a redirect mid-wait — check current URL before giving up
            current = self.driver.current_url
            if "feed" in current or "mynetwork" in current:
                logger.info("LinkedIn: ✅ Logged in (redirect detected)")
                return True
            logger.error(f"LinkedIn: Login error: {e}")
            return False

    def _build_url(self, keyword: str) -> str:
        params = {
            "keywords": keyword,
            "location": self.search_cfg.get("location", "India"),
            "f_LF": "f_AL",
        }
        date_code = DATE_MAP.get(self.search_cfg.get("date_posted", "past_week"), "")
        if date_code:
            params["f_TPR"] = date_code
        return "https://www.linkedin.com/jobs/search/?" + urlencode(params)

    def _fill_easy_apply(self) -> bool:
        """Steps through Easy Apply form. Returns True if submitted."""
        wait = WebDriverWait(self.driver, 10)
        profile = self.profile

        for step in range(12):
            human_delay(1.5, 2.5)

            # Check success
            for sel in ['//*[contains(text(),"application was sent")]',
                        '//*[contains(text(),"Application submitted")]']:
                try:
                    self.driver.find_element(By.XPATH, sel)
                    return True
                except NoSuchElementException:
                    pass

            # Fill phone
            for field in self.driver.find_elements(By.XPATH, '//input[@type="tel"]'):
                if field.is_displayed() and not field.get_attribute("value"):
                    field.send_keys(profile.get("phone", ""))
                    human_delay(0.2, 0.5)

            # Fill experience numbers
            for field in self.driver.find_elements(
                By.XPATH, '//input[@type="number" or contains(@id,"experience") or contains(@name,"experience")]'
            ):
                if field.is_displayed() and not field.get_attribute("value"):
                    field.send_keys(profile.get("years_of_experience", "3"))
                    human_delay(0.2, 0.4)

            # Fill city
            for field in self.driver.find_elements(
                By.XPATH, '//input[contains(@id,"city") or contains(@aria-label,"City")]'
            ):
                if field.is_displayed() and not field.get_attribute("value"):
                    field.send_keys(profile.get("current_city", ""))
                    human_delay(0.2, 0.4)

            # Radio buttons — click Yes
            for rb in self.driver.find_elements(
                By.XPATH, '//input[@type="radio"][contains(@value,"Yes") or contains(@id,"yes")]'
            ):
                if rb.is_displayed() and not rb.is_selected():
                    safe_click(self.driver, rb)
                    human_delay(0.2, 0.4)

            # Dropdowns — select first real option
            for sel_el in self.driver.find_elements(By.XPATH, '//select[not(@disabled)]'):
                if sel_el.is_displayed():
                    try:
                        sel_obj = Select(sel_el)
                        if sel_obj.first_selected_option.text.strip() in ["Select an option", "", "Please select"]:
                            opts = [o for o in sel_obj.options if o.get_attribute("value") and o.text.strip()]
                            if opts:
                                sel_obj.select_by_index(1)
                                human_delay(0.2, 0.4)
                    except Exception:
                        pass

            # AI-powered open-ended text fields (if ai_fn is set)
            ai_fn = getattr(self, 'ai_fn', None)
            if ai_fn:
                for field in self.driver.find_elements(By.XPATH, '//textarea[not(@disabled)]'):
                    if field.is_displayed() and not (field.get_attribute("value") or "").strip():
                        q = self._get_field_label(field)
                        if q:
                            ans = ai_fn(q)
                            if ans:
                                field.click()
                                slow_type(field, ans[:2000], 0.02, 0.05)
                                human_delay(0.3, 0.6)
                for field in self.driver.find_elements(By.XPATH, '//input[@type="text"][not(@disabled)]'):
                    if not field.is_displayed() or (field.get_attribute("value") or "").strip():
                        continue
                    fid = (field.get_attribute('id') or '').lower()
                    if any(k in fid for k in ['phone', 'city', 'experience', 'mobile']):
                        continue
                    q = self._get_field_label(field)
                    if q:
                        ans = ai_fn(q)
                        if ans:
                            field.click()
                            slow_type(field, ans[:200], 0.02, 0.05)
                            human_delay(0.2, 0.4)

            # Find Next/Review/Submit button
            next_btn = None
            for label in [
                '//button[span[text()="Submit application"]]',
                '//button[span[text()="Review"]]',
                '//button[span[text()="Next"]]',
                '//button[contains(@aria-label,"Submit application")]',
                '//button[contains(@aria-label,"Continue to next step")]',
            ]:
                try:
                    btn = self.driver.find_element(By.XPATH, label)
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
                close_popups(self.driver)
                return False

        return False

    def _apply_to_job_card(self, card) -> tuple:
        """Apply to a job card. Returns (Job, success_bool)."""
        wait = WebDriverWait(self.driver, 10)
        title, company, location, salary = "", "", "", ""

        try:
            safe_click(self.driver, card)
            human_delay(2, 3)

            wait.until(EC.presence_of_element_located(
                (By.XPATH, '//div[contains(@class,"jobs-details")]')
            ))

            try:
                title = self.driver.find_element(
                    By.XPATH, '//h1[contains(@class,"job-details-jobs-unified-top-card__job-title")]'
                ).text.strip()
            except NoSuchElementException:
                pass
            try:
                company = self.driver.find_element(
                    By.XPATH, '//div[contains(@class,"job-details-jobs-unified-top-card__company-name")]'
                ).text.strip()
            except NoSuchElementException:
                pass
            try:
                location = self.driver.find_element(
                    By.XPATH, '//span[contains(@class,"jobs-unified-top-card__bullet")]'
                ).text.strip()
            except NoSuchElementException:
                pass

            url = self.driver.current_url

            job = Job(
                portal="LinkedIn",
                title=title,
                company=company,
                location=location,
                job_url=url,
            )

            if self.tracker.already_applied(url):
                logger.info(f"    ⏭️ Already applied: {title}")
                job.apply_status = "skipped"
                return job, False

            if self.is_blacklisted(title, company):
                logger.info(f"    ⏭️ Blacklisted: {title} @ {company}")
                job.apply_status = "skipped"
                return job, False

            # Find Easy Apply button
            easy_btn = None
            for sel in [
                '//button[contains(@class,"jobs-apply-button") and contains(.,"Easy Apply")]',
                '//button[span[text()="Easy Apply"]]',
            ]:
                try:
                    easy_btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    break
                except TimeoutException:
                    pass

            if not easy_btn:
                logger.info(f"    ⏭️ No Easy Apply: {title}")
                job.apply_status = "skipped"
                return job, False

            safe_click(self.driver, easy_btn)
            human_delay(2, 3)

            success = self._fill_easy_apply()
            job.apply_status = "applied" if success else "failed"
            return job, success

        except StaleElementReferenceException:
            return Job(portal="LinkedIn", apply_status="failed"), False
        except Exception as e:
            logger.error(f"    ❌ LinkedIn apply error: {e}")
            close_popups(self.driver)
            return Job(portal="LinkedIn", apply_status="failed"), False
        finally:
            # Close modal if still open
            try:
                for btn in self.driver.find_elements(By.XPATH, '//button[@aria-label="Dismiss"]'):
                    if btn.is_displayed():
                        btn.click()
                        human_delay(0.5, 1)
                        try:
                            self.driver.find_element(
                                By.XPATH, '//button[span[text()="Discard"]]'
                            ).click()
                        except Exception:
                            pass
                        break
            except Exception:
                pass

    def search_and_apply(self) -> None:
        keywords = self.search_cfg.get("keywords", [])

        for keyword in keywords:
            if self.applied_count >= self.max_apps:
                break

            url = self._build_url(keyword)
            logger.info(f"LinkedIn: Searching '{keyword}'...")
            self.driver.get(url)
            human_delay(3, 5)
            self.driver.execute_script("window.scrollTo(0, 300);")
            human_delay(1, 2)

            cards = []
            for sel in [
                '//li[contains(@class,"jobs-search-results__list-item")]',
                '//div[contains(@class,"job-card-container")]',
            ]:
                cards = self.driver.find_elements(By.XPATH, sel)
                if cards:
                    break

            logger.info(f"LinkedIn: Found {len(cards)} job cards for '{keyword}'")

            for card in cards:
                if self.applied_count >= self.max_apps:
                    break
                job, success = self._apply_to_job_card(card)
                if success:
                    self.applied_count += 1
                    logger.info(f"    ✅ Applied: {job.title} @ {job.company}")
                self.tracker.add(job)
                human_delay(3, 6)

    def _get_field_label(self, element) -> str:
        """Return the question/label text for a form field."""
        try:
            aria = (element.get_attribute('aria-label') or '').strip()
            if aria:
                return aria
            for id_ in (element.get_attribute('aria-labelledby') or '').split():
                try:
                    t = self.driver.find_element(By.ID, id_).text.strip()
                    if t:
                        return t
                except Exception:
                    pass
            parent = element
            for _ in range(6):
                try:
                    parent = self.driver.execute_script(
                        "return arguments[0].parentElement;", parent
                    )
                    if not parent:
                        break
                    for sel in ['./label', './legend', './/label', './/legend', './/span[@class]']:
                        try:
                            t = parent.find_element(By.XPATH, sel).text.strip()
                            if t and len(t) > 3:
                                return t
                        except Exception:
                            pass
                except Exception:
                    break
        except Exception:
            pass
        return ""

    def post(self, text: str) -> bool:
        """Creates a LinkedIn post."""
        logger.info("LinkedIn: Creating post...")
        self.driver.get("https://www.linkedin.com/feed/")
        human_delay(3, 5)

        wait = WebDriverWait(self.driver, 20)
        try:
            start_btn = None
            for sel in [
                '//button[contains(@class,"share-box-feed-entry__trigger")]',
                '//span[contains(text(),"Start a post")]',
            ]:
                try:
                    start_btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    break
                except TimeoutException:
                    pass
            if not start_btn:
                logger.error("LinkedIn: Could not find 'Start a post' button")
                return False

            start_btn.click()
            human_delay(2, 3)

            editor = None
            for sel in ['//div[@role="textbox"]', '//div[contains(@class,"ql-editor")]']:
                try:
                    editor = wait.until(EC.presence_of_element_located((By.XPATH, sel)))
                    if editor.is_displayed():
                        break
                except TimeoutException:
                    pass

            if not editor:
                logger.error("LinkedIn: Post editor not found")
                return False

            editor.click()
            human_delay(0.5, 1)

            for i, line in enumerate(text.strip().split('\n')):
                if line:
                    slow_type(editor, line, 0.03, 0.08)
                if i < len(text.split('\n')) - 1:
                    editor.send_keys(Keys.SHIFT, Keys.ENTER)
                human_delay(0.1, 0.3)

            human_delay(2, 3)

            post_btn = None
            for sel in [
                '//button[contains(@class,"share-actions__primary-action")]',
                '//button[span[text()="Post"]]',
            ]:
                try:
                    post_btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    break
                except TimeoutException:
                    pass

            if not post_btn:
                logger.error("LinkedIn: Post button not found")
                return False

            post_btn.click()
            human_delay(3, 5)
            logger.info("LinkedIn: ✅ Post published!")
            return True

        except Exception as e:
            logger.error(f"LinkedIn: Post error: {e}")
            return False

    def get_inbox(self, limit: int = 20) -> list:
        """Fetch recent LinkedIn conversations."""
        logger.info("LinkedIn: Fetching inbox...")
        self.driver.get("https://www.linkedin.com/messaging/")
        human_delay(3, 5)

        wait = WebDriverWait(self.driver, 15)
        conversations = []

        try:
            wait.until(EC.presence_of_element_located(
                (By.XPATH, '//li[contains(@class,"msg-conversation")] | //li[.//a[contains(@href,"/messaging/thread/")]]')
            ))
            human_delay(1, 2)

            items = self.driver.find_elements(
                By.XPATH, '//li[contains(@class,"msg-conversation-listitem")]'
            )
            if not items:
                items = self.driver.find_elements(
                    By.XPATH, '//li[.//a[contains(@href,"/messaging/thread/")]]'
                )

            for item in items[:limit]:
                try:
                    sender, preview, ts, url, unread = "", "", "", "", False

                    for sel in [
                        './/span[contains(@class,"participant-names")]',
                        './/h3', './/strong',
                    ]:
                        try:
                            t = item.find_element(By.XPATH, sel).text.strip()
                            if t:
                                sender = t
                                break
                        except Exception:
                            pass

                    for sel in [
                        './/p[contains(@class,"snippet")]',
                        './/span[contains(@class,"snippet")]',
                        './/p',
                    ]:
                        try:
                            t = item.find_element(By.XPATH, sel).text.strip()
                            if t:
                                preview = t
                                break
                        except Exception:
                            pass

                    try:
                        ts = item.find_element(By.XPATH, './/time').text.strip()
                    except Exception:
                        pass

                    try:
                        link = item.find_element(
                            By.XPATH, './/a[contains(@href,"/messaging/")]'
                        )
                        url = link.get_attribute('href') or ''
                    except Exception:
                        pass

                    try:
                        item.find_element(
                            By.XPATH, './/*[contains(@class,"notification-badge") or contains(@class,"unread-indicator")]'
                        )
                        unread = True
                    except Exception:
                        pass

                    if sender or url:
                        conversations.append({
                            'sender': sender,
                            'preview': preview,
                            'ts': ts,
                            'url': url,
                            'unread': unread,
                        })
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"LinkedIn: Inbox error: {e}")

        logger.info(f"LinkedIn: Got {len(conversations)} conversations")
        return conversations

    def reply_to_conversation(self, url: str, text: str) -> bool:
        """Send a reply in a LinkedIn conversation."""
        logger.info("LinkedIn: Sending reply...")
        self.driver.get(url)
        human_delay(3, 5)

        wait = WebDriverWait(self.driver, 15)
        try:
            input_el = None
            for sel in [
                '//div[contains(@class,"msg-form__contenteditable")][@role="textbox"]',
                '//div[@role="textbox"][contains(@class,"contenteditable")]',
                '//div[@role="textbox"]',
            ]:
                try:
                    input_el = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    if input_el.is_displayed():
                        break
                except TimeoutException:
                    pass

            if not input_el:
                logger.error("LinkedIn: Reply input not found")
                return False

            input_el.click()
            human_delay(0.5, 1)

            lines = text.strip().split('\n')
            for i, line in enumerate(lines):
                if line:
                    slow_type(input_el, line, 0.02, 0.05)
                if i < len(lines) - 1:
                    input_el.send_keys(Keys.SHIFT, Keys.ENTER)
                human_delay(0.1, 0.2)

            human_delay(1, 2)

            sent = False
            for sel in [
                '//button[contains(@class,"msg-form__send-button")]',
                '//button[@aria-label="Send"]',
                '//button[contains(@aria-label,"Send")]',
            ]:
                try:
                    btn = wait.until(EC.element_to_be_clickable((By.XPATH, sel)))
                    btn.click()
                    sent = True
                    break
                except TimeoutException:
                    pass

            if not sent:
                input_el.send_keys(Keys.RETURN)

            human_delay(2, 3)
            logger.info("LinkedIn: ✅ Reply sent!")
            return True

        except Exception as e:
            logger.error(f"LinkedIn: Reply error: {e}")
            return False
