"""
core/browser.py - Stealth Chrome driver setup + human-like helpers
"""

import os
import time
import random
import logging

logger = logging.getLogger(__name__)

DEFAULT_CHROME_PROFILE = os.path.join(
    os.environ.get("LOCALAPPDATA", ""),
    "Google", "Chrome", "User Data"
)


def get_driver(headless: bool = False, user_data_dir: str = "", profile_dir: str = "Default"):
    """
    Returns a stealth Chrome WebDriver.
    Pass user_data_dir to reuse your real Chrome profile (saved passwords,
    cookies, existing sessions).  Chrome must be fully closed first.
    """
    _use_profile = bool(user_data_dir and os.path.exists(user_data_dir))

    try:
        import undetected_chromedriver as uc
        options = uc.ChromeOptions()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--window-size=1366,768")
        options.add_argument("--disable-notifications")
        options.add_argument("--disable-password-manager-reauthentication")
        if _use_profile:
            options.add_argument(f"--user-data-dir={user_data_dir}")
            options.add_argument(f"--profile-directory={profile_dir}")
            logger.info(f"Using Chrome profile: {user_data_dir} / {profile_dir}")
        else:
            options.add_argument(
                "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        driver = uc.Chrome(options=options, use_subprocess=True)
        logger.info("Browser started (undetected stealth mode)")
        return driver

    except ImportError:
        pass

    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service
        from webdriver_manager.chrome import ChromeDriverManager

        options = Options()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-notifications")
        options.add_argument("--disable-password-manager-reauthentication")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        if _use_profile:
            options.add_argument(f"--user-data-dir={user_data_dir}")
            options.add_argument(f"--profile-directory={profile_dir}")
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        driver.execute_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        return driver

    except ImportError:
        raise RuntimeError(
            "No browser driver available.\n"
            "Run: pip install undetected-chromedriver selenium webdriver-manager"
        )


def human_delay(min_sec: float = 1.2, max_sec: float = 3.5):
    """Random human-like pause."""
    time.sleep(random.uniform(min_sec, max_sec))


def slow_type(element, text: str, min_delay: float = 0.04, max_delay: float = 0.15):
    """Types text character by character with random delays."""
    element.clear()
    for char in text:
        element.send_keys(char)
        time.sleep(random.uniform(min_delay, max_delay))


def safe_click(driver, element):
    """Clicks element, falls back to JS click if intercepted."""
    try:
        element.click()
    except Exception:
        driver.execute_script("arguments[0].click();", element)


def close_popups(driver):
    """Dismisses common modal popups."""
    from selenium.webdriver.common.by import By
    selectors = [
        '//button[@aria-label="Dismiss"]',
        '//button[contains(@class,"modal__dismiss")]',
        '//button[contains(@class,"close")][@aria-label]',
        '//div[contains(@class,"modal")]//button[contains(text(),"Close")]',
    ]
    for sel in selectors:
        try:
            btns = driver.find_elements(By.XPATH, sel)
            for btn in btns:
                if btn.is_displayed():
                    btn.click()
                    time.sleep(0.5)
        except Exception:
            pass
