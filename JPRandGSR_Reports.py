import logging
import math
import os
import time
import unittest
from datetime import datetime

from dotenv import load_dotenv
from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    TimeoutException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

load_dotenv()

# Root logger name for this test module (matches JPRandGSR_Reports.py)
LOG_NAME = "JPRGSRReports"


def _read_non_negative_number(env_key, default, as_int=False):
    """Read a non-negative number from the environment; raises ValueError on invalid input."""
    raw = os.getenv(env_key, str(default))
    if raw is None or not str(raw).strip():
        raise ValueError(f"{env_key} is empty")
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError) as e:
        raise ValueError(f"{env_key} must be a number, got {raw!r}") from e
    if not math.isfinite(val) or val < 0:
        raise ValueError(f"{env_key} must be a non-negative finite number, got {raw!r}")
    return int(val) if as_int else val


# Optional: seconds to wait after PDF export success (download/backend); lower for speed, raise if flaky
# Longer explicit wait for slow views (JPR after Generate, post-Proceed app shell)
# Max wait for main nav to appear after clicking 2FA Proceed
try:
    REPORT_PDF_EXPORT_GRACE_SEC = _read_non_negative_number("REPORT_PDF_EXPORT_GRACE_SEC", 8, as_int=False)
    AFTER_CLICK_WAIT_SEC = _read_non_negative_number("AFTER_CLICK_WAIT_SEC", 3, as_int=False)
    ELEMENT_WAIT_LONG_SEC = _read_non_negative_number("ELEMENT_WAIT_LONG_SEC", 50, as_int=True)
    POST_PROCEED_NAV_WAIT_SEC = _read_non_negative_number("POST_PROCEED_NAV_WAIT_SEC", 45, as_int=True)
except ValueError as e:
    raise SystemExit(
        f"Invalid environment configuration: {e}. Check REPORT_PDF_EXPORT_GRACE_SEC, "
        "AFTER_CLICK_WAIT_SEC, ELEMENT_WAIT_LONG_SEC, POST_PROCEED_NAV_WAIT_SEC in .env."
    ) from e

# Set RF_TEST_EMAIL and RF_TEST_PASSWORD in environment or .env (defaults are for local runs only)
RF_TEST_EMAIL = os.getenv("RF_TEST_EMAIL", "prasanaa@recruiterflow.com")
RF_TEST_PASSWORD = os.getenv("RF_TEST_PASSWORD", "Recruiterflow@123")
RF_TEST_JOB_NAME = os.getenv("RF_TEST_JOB_NAME", "Test QA Job")

# Header user menu: same for JPR entry and logout. Do not hide #floating-panel-main with
# display:none before locating this — the profile control can live in that subtree.
HEADER_PROFILE_XPATH = (
    "//div[@class='user-name'] | //img[@alt='User'] | "
    "//div[contains(@class,'user-img-first-letter')]"
)


def _validate_runtime_config():
    """
    Assert credentials and string settings are usable before the browser starts.
    """
    if not (RF_TEST_EMAIL and str(RF_TEST_EMAIL).strip()):
        raise ValueError("RF_TEST_EMAIL must be a non-empty string (set in .env or environment).")
    if not (RF_TEST_PASSWORD and str(RF_TEST_PASSWORD).strip()):
        raise ValueError("RF_TEST_PASSWORD must be a non-empty string (set in .env or environment).")
    if not (RF_TEST_JOB_NAME and str(RF_TEST_JOB_NAME).strip()):
        raise ValueError("RF_TEST_JOB_NAME must be a non-empty string.")
    # Numeric values were validated in _read_non_negative_number; double-check invariants
    assert math.isfinite(REPORT_PDF_EXPORT_GRACE_SEC) and REPORT_PDF_EXPORT_GRACE_SEC >= 0
    assert math.isfinite(AFTER_CLICK_WAIT_SEC) and AFTER_CLICK_WAIT_SEC >= 0
    assert isinstance(ELEMENT_WAIT_LONG_SEC, int) and ELEMENT_WAIT_LONG_SEC >= 0
    assert isinstance(POST_PROCEED_NAV_WAIT_SEC, int) and POST_PROCEED_NAV_WAIT_SEC >= 0
#Smoke Test dec 19 score card check
#Smoke test Generate summary report production sep 11

# Configure logging
def setup_logger():
    """Setup logger with file and console handlers"""
    # Create logs directory if it doesn't exist
    logs_dir = "logs"
    os.makedirs(logs_dir, exist_ok=True)
    if not os.access(logs_dir, os.W_OK):
        raise OSError(f"Log directory is not writable: {os.path.abspath(logs_dir)}")

    # Create logger
    log = logging.getLogger(LOG_NAME)
    log.setLevel(logging.DEBUG)
    
    # Clear existing handlers to avoid duplicates
    log.handlers.clear()
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s'
    )
    simple_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s'
    )
    
    # File handler for detailed logs
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_handler = logging.FileHandler(f'{logs_dir}/login_validation_{timestamp}.log')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(detailed_formatter)
    
    # Console handler for important messages
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(simple_formatter)
    
    # Add handlers to logger
    log.addHandler(file_handler)
    log.addHandler(console_handler)
    log.propagate = False

    assert log.handlers, "setup_logger() must register at least one handler"
    return log

# Initialize logger
logger = setup_logger()
assert logger.handlers, "root test logger must have handlers"

try:
    _validate_runtime_config()
except ValueError as err:
    logger.error("Configuration validation failed: %s", err)
    raise SystemExit(1) from err
logger.info(
    "Configuration OK: job_name=%r, long_wait=%ss, post_proceed=%ss",
    RF_TEST_JOB_NAME,
    ELEMENT_WAIT_LONG_SEC,
    POST_PROCEED_NAV_WAIT_SEC,
)


class SoftAssert:
    """Custom Soft Assertion class for collecting assertion failures"""
    
    def __init__(self):
        self.errors = []
        self.logger = logging.getLogger(f"{LOG_NAME}.SoftAssert")
    
    def soft_assert_equal(self, actual, expected, message=""):
        """Soft assertion for equality check"""
        try:
            assert actual == expected, message
            success_msg = f"✅ PASS: {message if message else f'Expected: {expected}, Actual: {actual}'}"
            print(success_msg)
            self.logger.info(f"Soft Assert PASSED - {message if message else f'Expected: {expected}, Actual: {actual}'}")
        except AssertionError as err:
            error_msg = f"❌ FAIL: {message if message else str(err)}"
            print(error_msg)
            self.logger.error(
                f"Soft Assert FAILED - {message if message else str(err)} - "
                f"Expected: {expected}, Actual: {actual}"
            )
            self.errors.append(error_msg)
    
    def soft_assert_true(self, condition, message=""):
        """Soft assertion for true condition"""
        try:
            assert condition, message
            success_msg = f"✅ PASS: {message if message else 'Condition is True'}"
            print(success_msg)
            self.logger.info(f"Soft Assert PASSED - {message if message else 'Condition is True'}")
        except AssertionError:
            error_msg = f"❌ FAIL: {message if message else 'Condition is False'}"
            print(error_msg)
            self.logger.error(f"Soft Assert FAILED - {message if message else 'Condition is False'}")
            self.errors.append(error_msg)

    def soft_assert_false(self, condition, message=""):
        """Soft assertion for false condition"""
        try:
            assert not condition, message
            success_msg = f"✅ PASS: {message if message else 'Condition is False'}"
            print(success_msg)
            self.logger.info(f"Soft Assert PASSED - {message if message else 'Condition is False'}")
        except AssertionError:
            error_msg = f"❌ FAIL: {message if message else 'Condition is True'}"
            print(error_msg)
            self.logger.error(f"Soft Assert FAILED - {message if message else 'Condition is True'}")
            self.errors.append(error_msg)

    def soft_assert_contains(self, container, item, message=""):
        """Soft assertion for containment check"""
        try:
            assert item in container, message
            success_msg = f"✅ PASS: {message if message else f'{item} found in {container}'}"
            print(success_msg)
            self.logger.info(f"Soft Assert PASSED - {message if message else f'{item} found in {container}'}")
        except AssertionError:
            error_msg = f"❌ FAIL: {message if message else f'{item} not found in {container}'}"
            print(error_msg)
            self.logger.error(f"Soft Assert FAILED - {message if message else f'{item} not found in {container}'}")
            self.errors.append(error_msg)

    def assert_all(self):
        """Check if there are any soft assertion failures and raise if found"""
        assert isinstance(self.errors, list), "SoftAssert.errors must be a list"
        if self.errors:
            error_summary = f"\n{'='*60}\n🚨 SOFT ASSERTION FAILURES SUMMARY:\n{'='*60}\n"
            for i, error in enumerate(self.errors, 1):
                error_summary += f"{i}. {error}\n"
            error_summary += f"{'='*60}\nTotal Failures: {len(self.errors)}\n{'='*60}"
            print(error_summary)
            self.logger.critical(f"SOFT ASSERTION SUMMARY: {len(self.errors)} assertion(s) failed")
            for i, error in enumerate(self.errors, 1):
                self.logger.critical(f"Failure {i}: {error}")
            raise AssertionError(f"Soft Assertion Failures: {len(self.errors)} assertion(s) failed")
        else:
            success_msg = "🎉 All soft assertions passed successfully!"
            print(success_msg)
            self.logger.info("All soft assertions passed successfully")
    
    def get_error_count(self):
        """Get the number of assertion failures"""
        return len(self.errors)
    
    def clear_errors(self):
        """Clear all collected errors"""
        self.logger.info(f"Clearing {len(self.errors)} collected errors")
        self.errors.clear()


class TestAssertions(unittest.TestCase):

    def setUp(self):
        # Initialize logger for test class
        self.logger = logging.getLogger(f"{LOG_NAME}.TestAssertions")
        self.logger.info("=" * 60)
        self.logger.info("STARTING TEST SETUP")
        self.logger.info("=" * 60)
        
        # Initialize soft assertion instance
        self.logger.info("Initializing SoftAssert instance")
        self.soft_assert = SoftAssert()
        
        # Setup Chrome driver with proper service and options
        self.logger.info("Setting up Chrome WebDriver with options")
        chrome_options = Options()
        chrome_options.page_load_strategy = "eager"  # do not block on subresources; speeds navigation
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--disable-gpu")
        chrome_options.add_argument("--remote-debugging-port=9222")
        chrome_options.add_argument("--disable-web-security")
        chrome_options.add_argument("--allow-running-insecure-content")
        chrome_options.add_argument("--disable-extensions")
        chrome_options.add_argument("--disable-features=Translate,IntensiveWakeUpThrottling")
        
        try:
            service = Service(ChromeDriverManager().install())
            self.logger.info("ChromeDriver service created successfully")
            
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            self.logger.info("Chrome WebDriver initialized successfully")
            
            self.logger.info("Navigating to login page: https://recruiterflow.com/login")
            self.driver.get("https://recruiterflow.com/login")
            
            # Maximize the browser window
            self.driver.maximize_window()
            self.logger.info("Browser window maximized")
            
            self.wait = WebDriverWait(self.driver, 20)  # Increased default timeout
            self.wait_long = WebDriverWait(self.driver, ELEMENT_WAIT_LONG_SEC)
            self.logger.info(
                "WebDriverWait initialized: default 20s, long %ss",
                ELEMENT_WAIT_LONG_SEC,
            )
            
            # Get the title of the page
            self.title = self.driver.title
            print("Page Title:", self.title)
            self.logger.info(f"Page title retrieved: {self.title}")
            
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.XPATH, "//*[@placeholder='Enter email ID']"))
            )
            self.logger.info("Test setup completed successfully")
            
        except Exception as e:
            self.logger.error(f"Error during test setup: {str(e)}")
            raise

    def test_assertions(self):
        self.logger.info("=" * 60)
        self.logger.info("STARTING TEST EXECUTION")
        self.logger.info("=" * 60)
        driver = self.driver

        # 1. Soft assertion for title check
        self.logger.info("Starting page title validation")
        self.soft_assert.soft_assert_equal(driver.title, "Login", "Page title validation")

        # Sign-in button validation with soft assertion
        self.logger.info("Validating login button presence and visibility")
        try:
            login_button = self.wait.until(EC.element_to_be_clickable((By.XPATH, "//div[@class='login-row sign-in-btn-container']")))
            self.logger.debug("Login button element found successfully")
            self.soft_assert.soft_assert_true(login_button.is_displayed(), "Login button visibility check")
        
        except NoSuchElementException as e:
            self.logger.error(f"Login button element not found: {str(e)}")
            self.soft_assert.soft_assert_true(False, "Login button presence check - Element not found")

        # Button clickability validation with soft assertion
        self.logger.info("Validating login button clickability")
        try:
            button = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//div[@class='login-row sign-in-btn-container']"))
            )
            self.logger.debug("Login button is clickable")
            self.soft_assert.soft_assert_true(True, "Login button clickability check")
        except TimeoutException as e:
            self.logger.error(f"Login button not clickable within timeout: {str(e)}")
            self.soft_assert.soft_assert_true(False, "Login button clickability check - Button not clickable")

        # Step 2: Validate username and password fields exist with soft assertions
        self.logger.info("Locating and validating login form elements")
        try:
            username_field = self.wait.until(EC.presence_of_element_located((By.XPATH, "//*[@placeholder='Enter email ID']")))
            self.logger.debug("Username field located successfully")
            
            password_field = self.wait.until(EC.presence_of_element_located((By.XPATH, "//*[@placeholder='Enter password']")))
            self.logger.debug("Password field located successfully")
            
            login_button = self.wait.until(EC.element_to_be_clickable((By.XPATH, "//div[@class='login-row sign-in-btn-container']")))
            self.logger.debug("Login button located successfully")

            self.soft_assert.soft_assert_true(username_field.is_displayed(), "Username field visibility check")
            self.soft_assert.soft_assert_true(password_field.is_displayed(), "Password field visibility check")
            self.soft_assert.soft_assert_true(login_button.is_displayed(), "Login button visibility check")

            print("✅ Login page elements validation completed")
            self.logger.info("All login form elements validated successfully")
            
            self.logger.info("Entering login credentials")
            username_field.send_keys(RF_TEST_EMAIL)
            self.logger.debug("Username entered")

            password_field.send_keys(RF_TEST_PASSWORD)
            self.logger.debug("Password entered")
            
            self.logger.info("Clicking login button")
            login_url = driver.current_url
            login_button.click()
            time.sleep(AFTER_CLICK_WAIT_SEC)

            def _post_login_settled(d):
                if d.find_elements(By.XPATH, "//button[contains(text(), 'Proceed')]"):
                    return True
                if d.current_url != login_url:
                    return True
                fields = d.find_elements(By.XPATH, "//*[@placeholder='Enter email ID']")
                if not fields:
                    return True
                try:
                    return not fields[0].is_displayed()
                except NoSuchElementException:
                    return True

            WebDriverWait(driver, 25).until(_post_login_settled)
            self.logger.info("Login button clicked successfully")
            
        except Exception as e:
            self.logger.error(f"Error during login form interaction: {str(e)}")
            raise
       
        current_url = driver.current_url
        print("Current URL:", current_url)
        self.logger.info(f"Current URL after login attempt: {current_url}")
        
        # Proceed Button click code
        # Note: do not use one try/except for "find" and "wait after click" or TimeoutException
        # from a slow app shell is reported incorrectly as "Proceed not found".
        self.logger.info("Checking for proceed button")
        try:
            proceed_button = self.wait.until(
                EC.visibility_of_element_located(
                    (By.XPATH, "//button[contains(text(), 'Proceed')]")
                )
            )
        except TimeoutException:
            print("Proceed button not found or not visible for this user. Skipping...")
            self.logger.info(
                "Proceed button not found or not visible for this user. Skipping..."
            )
        else:
            self.logger.debug("Proceed button found")
            if proceed_button.is_enabled():
                print("Element is enabled. Proceeding to click...")
                self.logger.info("Proceed button is enabled, clicking it")
                proceed_button.click()
                time.sleep(AFTER_CLICK_WAIT_SEC)
                self.logger.info("Proceed button clicked successfully")
                WebDriverWait(self.driver, POST_PROCEED_NAV_WAIT_SEC).until(
                    EC.visibility_of_element_located(
                        (By.XPATH, "//*[@id='root']/div/div[1]/div[1]/ul/li[2]")
                    )
                )
            else:
                print("Element is disabled. Cannot click.")
                self.logger.warning("Proceed button is disabled, cannot click")
        
        print("✅ Login completed successfully")
        self.logger.info("Login process completed successfully")
        # Candidate tab must be ready before JPRandGSR_Reports (first action waits for it)
        self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@id='root']/div/div[1]/div[1]/ul/li[2]")
            )
        )



        # Generate JPR and GSR reports
        self.JPRandGSR_Reports()
        self.soft_assert.assert_all()

    def _dismiss_beamer_overlay_if_present(self):
        """Dismiss Beamer announcement overlay if present so it doesn't block clicks."""
        try:
            overlay = self.driver.find_elements(By.CSS_SELECTOR, "[class*='beamer']")
            for el in overlay:
                try:
                    self.driver.execute_script("arguments[0].style.display = 'none';", el)
                except Exception as exc:
                    self.logger.debug("Beamer per-element dismiss failed: %s", exc)
        except Exception as exc:
            self.logger.debug("Beamer overlay scan failed: %s", exc)

    def _dismiss_floating_panel_jpr_if_open(self):
        """
        JPR keeps #floating-panel-main above the main canvas; it can intercept profile clicks.
        We must NOT set display:none/visibility:hidden on that node: the user menu can be a
        descendant, which would make the profile "missing" to Selenium. Use pointer-events
        and lower stacking so the header can be targeted, plus Escape to close any drawer.
        """
        try:
            if not self.driver.find_elements(By.ID, "floating-panel-main"):
                return
            self.logger.info("Toning down JPR floating panel hit target for logout (keep layout visible)")
            self.driver.execute_script(
                """
                const n = document.getElementById('floating-panel-main');
                if (!n) return;
                n.style.setProperty('pointer-events', 'none', 'important');
                n.style.setProperty('z-index', '0', 'important');
                """
            )
            try:
                body = self.driver.find_element(By.TAG_NAME, "body")
                for _ in range(3):
                    body.send_keys(Keys.ESCAPE)
                    time.sleep(0.25)
            except Exception as exc:
                self.logger.debug("Escape after panel tone-down: %s", exc)
        except Exception as exc:
            self.logger.debug("Floating JPR panel dismiss: %s", exc)

    def _safe_click(self, element, description="element", prefer_js=False):
        """
        Click with scroll-into-view. If prefer_js (e.g. header after JPR), use JS click
        so ElementClickInterceptedException from overlays does not occur.
        """
        if element is None:
            self.logger.error("_safe_click: element is None (%s)", description)
            raise ValueError(f"Cannot _safe_click: element is None ({description})")
        # Header profile should stay in the top region; "center" can keep panels over the bar
        block = "start" if "profile" in description.lower() or "logout" in description.lower() else "center"
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block: arguments[1], inline: 'nearest'});", element, block
        )
        time.sleep(0.2)
        if prefer_js:
            self.driver.execute_script("arguments[0].click();", element)
            self.logger.info("%s clicked successfully (JS)", description)
        else:
            try:
                element.click()
            except (ElementClickInterceptedException, Exception) as exc:
                self.logger.debug("Native click failed, using JS click for %s: %s", description, exc)
                self.driver.execute_script("arguments[0].click();", element)
            self.logger.info(f"{description} clicked successfully")
        time.sleep(AFTER_CLICK_WAIT_SEC)

    def _find_export_to_pdf(self, step_label="Export to PDF"):
        """
        'Export to PDF' can be slow to render after JPR 'Generate Report'; JPR also may not
        use exact string equality for the label. Tries a few XPaths with a long wait.
        """
        last_exc = None
        for by, loc in [
            (By.XPATH, "//button[contains(.,'Export to PDF')]"),
            (By.XPATH, "//a[contains(.,'Export to PDF')]"),
            (By.XPATH, "//*[@role='button'][contains(.,'Export to PDF')]"),
            (By.XPATH, "//*[normalize-space()='Export to PDF']"),
        ]:
            try:
                return self.wait_long.until(
                    EC.element_to_be_clickable((by, loc))
                )
            except TimeoutException as e:
                self.logger.debug(
                    "Export to PDF locator miss (%s, %r): %s", by, loc, e
                )
                last_exc = e
        raise TimeoutException(
            f"{step_label} not found after {ELEMENT_WAIT_LONG_SEC}s"
        ) from last_exc

    def _find_generate_search_summary_back(self, step_label="GSR back button"):
        """Back control may render late or with slightly different classes after GSR success."""
        for by, loc in [
            (By.CSS_SELECTOR, ".generate-search-summary-back-button"),
            (By.CSS_SELECTOR, "button.generate-search-summary-back-button"),
            (By.XPATH, "//button[contains(@class,'generate-search-summary-back')]"),
            (By.XPATH, "//*[@class='generate-search-summary-back-button']"),
            (By.XPATH, "//*[@id='root']//button[contains(.,'Back')][1]"),
        ]:
            try:
                return self.wait_long.until(
                    EC.element_to_be_clickable((by, loc))
                )
            except TimeoutException as e:
                self.logger.debug("GSR back locator miss (%s, %r): %s", by, loc, e)
                continue
        raise TimeoutException(
            f"{step_label} not found after {ELEMENT_WAIT_LONG_SEC}s"
        )

    def _find_update_stage_primary(self, context_element):
        """
        Locate the GSR/row 'Update' (or Save) CTA. Original UI expected hover before it appears.
        """
        for hover_target in (context_element, None):
            if hover_target is not None:
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center'});", hover_target
                    )
                    time.sleep(0.2)
                    ActionChains(self.driver).move_to_element(hover_target).perform()
                except Exception as err:
                    self.logger.debug("Hover for Update CTA: %s", err)
                time.sleep(0.3)
            self._dismiss_beamer_overlay_if_present()
            for by, value in [
                (
                    By.XPATH,
                    (
                        "//*[(name()='div' or name()='section') and ("
                        "  contains(@class,'search-summary') or contains(@class,'search_summary'))"
                        ")]//button["
                        "  not(contains(.,'Export') or contains(.,'Back') or contains(.,'Cancel'))]["
                        "  contains(translate(.,'UPDATE','update'),'update')]"
                    ),
                ),
                (
                    By.XPATH,
                    (
                        "//*[contains(@class,'search-summary') or contains(@class,'search_summary')]"
                        "//*[(name()='button' or name()='a' or @role='button')]"
                        "[("
                        " contains(translate(.,'UPDATE','update'),'update') or"
                        " contains(translate(.,'SAVE','save'),'save') or"
                        " contains(translate(.,'APPLY','apply'),'apply')"
                        ")]"
                    ),
                ),
                (
                    By.XPATH,
                    (
                        "//button[contains(@class,'rf-careers-custom-btn-primary') and "
                        "contains(@class,'btn-primary')]"
                    ),
                ),
                (By.CSS_SELECTOR, "button.rf-careers-custom-btn-primary.btn.btn-primary"),
                (
                    By.XPATH,
                    (
                        "//*[(local-name()='a' or local-name()='button') and "
                        "contains(@class,'rf-careers-custom-btn-primary') and "
                        "contains(@class,'btn-primary')]"
                    ),
                ),
                (By.XPATH, "//*[@class='rf-careers-custom-btn-primary  btn btn-primary']"),
                (By.XPATH, "//*[@class='rf-careers-custom-btn-primary btn btn-primary']"),
            ]:
                try:
                    el = WebDriverWait(self.driver, 5).until(
                        EC.element_to_be_clickable((by, value))
                    )
                    self.logger.debug("Update CTA (XPath): %s", value[:80] if value else by)
                    return el
                except TimeoutException:
                    continue
        try:
            el = self.driver.execute_script(
                """
        const inViewport = (b) => {
            if (!b) return false;
            const s = getComputedStyle(b);
            if (s.display === "none" || s.visibility === "hidden" || s.opacity === "0")
                return false;
            return b.offsetWidth > 0 && b.offsetHeight > 0;
        };
        const pickFrom = (root) => {
            if (!root) return null;
            for (const b of root.querySelectorAll("button, [role=button]")) {
                if (!inViewport(b)) continue;
                const t = (b.textContent || "").replace(/\\s+/g, " ").trim();
                if (t && t.length < 80) {
                    if (/\\bupdate\\b|save changes|^(save|apply)$/i.test(t) &&
                        !/export|back|cancel|generate|pdf|search progress/i.test(t)
                    ) {
                        return b;
                    }
                }
            }
            for (const b of root.querySelectorAll('button[class*="btn-primary"]')) {
                if (!inViewport(b)) continue;
                const c = (b.getAttribute("class") || "");
                if (c.indexOf("rf-careers") >= 0 && c.indexOf("btn-primary") >= 0)
                    return b;
            }
            return null;
        };
        const r = document.querySelector('[class*="search-summary"]') || document.getElementById("root");
        return pickFrom(r) || (document.getElementById("root")
            ? pickFrom(document.getElementById("root")) : null);
        """
            )
        except Exception as e:
            self.logger.debug("JS find Update CTA: %s", e)
            el = None
        if el is not None:
            self.logger.debug("Update CTA (JS search)")
        return el

    def JPRandGSR_Reports(self):

        """Generate JPR and GSR reports"""
        if not getattr(self, "driver", None):
            self.logger.error("JPRandGSR_Reports called without a WebDriver instance")
            raise RuntimeError("WebDriver must be initialized before JPRandGSR_Reports()")
        self.logger.info("Generating JPR and GSR reports")

        # Profile: open user menu, then select agency account
        self.logger.info("Locating profile / user control (header)")
        w = WebDriverWait(self.driver, 10)
        profile_button = w.until(
            EC.element_to_be_clickable((By.XPATH, HEADER_PROFILE_XPATH))
        )
        self.soft_assert.soft_assert_true(
            profile_button.is_displayed(), "Profile / user control visible"
        )
        self.logger.debug("Profile / user control found, clicking")
        profile_button.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Profile / user control clicked; waited %ss after click", AFTER_CLICK_WAIT_SEC)

        self.logger.info("Locating Recruiterflow Agency Demo account option")
        w2 = WebDriverWait(self.driver, 10)
        agency_demo = w2.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//p[contains(.,'Recruiterflow Agency Demo')]",
                )
            )
        )
        self.soft_assert.soft_assert_true(
            agency_demo.is_displayed(), "Recruiterflow Agency Demo account option visible"
        )
        self.logger.debug("Recruiterflow Agency Demo option found, clicking")
        agency_demo.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Recruiterflow Agency Demo option clicked; waited %ss after click", AFTER_CLICK_WAIT_SEC)

        click_candidate_navbar = self.wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[1]/div[1]/ul/li[2]")))
        self.logger.debug("Candidate navbar located successfully")
        self.soft_assert.soft_assert_true(click_candidate_navbar.is_displayed(), "Candidate navbar visibility check")
        click_candidate_navbar.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Candidate navbar clicked successfully")

        job_locators = [
            (By.XPATH, "//*[@id='2']/div[3]/a[2]/div"),
            (By.XPATH, "//a[contains(text(),'Job')]"),
            (By.XPATH, "//a[contains(.,'Jobs')]"),
            (By.CSS_SELECTOR, "a[href*='job']"),
        ]
        click_job = None
        for by, value in job_locators:
            try:
                click_job = WebDriverWait(self.driver, 10).until(
                    EC.visibility_of_element_located((by, value))
                )
                break
            except TimeoutException:
                continue
        if not click_job:
            raise TimeoutException("Job icon not found with any locator")
        self.logger.debug("Job located successfully")
        self.soft_assert.soft_assert_true(click_job.is_displayed(), "Job Icon visibility check")
        click_job.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Job Icon Button clicked successfully")

        search_job = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//input[@class='form-control-input search-input']")
            )
        )
        self.logger.debug("Job search input located successfully")
        self.soft_assert.soft_assert_true(search_job.is_displayed(), "Job search input visibility check")
        search_job.send_keys(RF_TEST_JOB_NAME)
        self.logger.info("Job searched successfully")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        job_click_three_dots = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@class='job-action-dropdown-container dropdown']")
            )
        )
        self.logger.debug("Job three-dots menu located")
        self.soft_assert.soft_assert_true(
            job_click_three_dots.is_displayed(), "Job three-dots menu visibility check"
        )
        job_click_three_dots.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Job three-dots menu clicked")

        click_generate_search_summary = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[text()='Generate Search Summary']"))
        )
        self.logger.debug("Generate Search Summary action located")
        self.soft_assert.soft_assert_true(
            click_generate_search_summary.is_displayed(), "Generate Search Summary visibility"
        )
        click_generate_search_summary.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Generate Search Summary clicked")
        
        #get job and company name
        job_title_el = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@class='generate-search-summary-content-title']")
            )
        )
        job_and_company_name = job_title_el.text
        self.logger.info("GSR job/company title: %s", job_and_company_name)
        self.soft_assert.soft_assert_true(
            bool((job_and_company_name or "").strip()),
            "GSR: job/company title on summary page must be non-empty",
        )

        self._dismiss_beamer_overlay_if_present()
        gsr_generate_footer = self.wait.until(
            EC.visibility_of_element_located(
                (By.CSS_SELECTOR, ".generate-search-summary-footer-button")
            )
        )
        self.logger.debug("GSR generate footer button located")
        self.soft_assert.soft_assert_true(
            gsr_generate_footer.is_displayed(), "GSR generate footer button visibility"
        )
        self._safe_click(gsr_generate_footer, "GSR generate footer")

        #Some actions added

        #Edit stage name button

        click_stagename = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div[1]/div[1]/div/div[2]"))
        )
        self.logger.debug("click_stagename action located")
        self.soft_assert.soft_assert_true(
            click_stagename.is_displayed(), "click_stagename visibility"
        )
        click_stagename.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("click_stagename clicked")

        click_editbutton = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div[1]/div[1]/div/div[2]/button[1]"))
        )
        self.logger.debug(" click_editbutton located")
        self.soft_assert.soft_assert_true(
            click_editbutton.is_displayed(), "click_editbutton visibility"
        )
        click_editbutton.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("click_stagename clicked")


        stagenameupdatebutton= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@class='rf-careers-custom-btn-primary  btn btn-primary']"))
        )
        self.logger.debug("stagenameupdatebutton located")
        self.soft_assert.soft_assert_true(
            stagenameupdatebutton.is_displayed(), "stagenameupdatebutton visibility"
        )
        stagenameupdatebutton.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("stagenameupdatebutton clicked")

        #hovercandidate

        HoverCandidateDetails= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//tr[1][@class='editable-row']"))
        )
        self.logger.debug("HoverCandidateDetails located")
        self.soft_assert.soft_assert_true(
            HoverCandidateDetails.is_displayed(), "HoverCandidateDetails visibility"
        )
        HoverCandidateDetails.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("HoverCandidateDetails clicked")

        
        #clickeditbutton
 
        EditButtonCandidateDetails= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div/div[1]/div/div[3]/table/tbody/tr[1]/td[6]/div/button[3]/span"))
        )
        self.logger.debug("EditButtonCandidateDetails located")
        self.soft_assert.soft_assert_true(
            EditButtonCandidateDetails.is_displayed(), "EditButtonCandidateDetails visibility"
        )
        EditButtonCandidateDetails.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditButtonCandidateDetails clicked")

        #Editing the candidates fields

        #candidate name

        EditCandidatename= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div/div[2]/div/div/input"))
        )
        self.logger.debug("EditCandidatename located")
        self.soft_assert.soft_assert_true(
            EditCandidatename.is_displayed(), "EditButtonCandidateDetails visibility"
        )
        EditCandidatename.send_keys(Keys.SPACE + "Updated")
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditButtonCandidateDetails clicked")


        #Candidate Current title.

        EditCandidatecurrenttitle= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div/div[3]/div/div/input"))
        )
        self.logger.debug("EditCandidatecurrenttitle located")
        self.soft_assert.soft_assert_true(
            EditCandidatecurrenttitle.is_displayed(), "EditCandidatecurrenttitle visibility"
        )
        EditCandidatecurrenttitle.send_keys("Test title")
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditCandidatecurrenttitle clicked")

        #Candidate Current Company.

        EditCandidatecurrentcompany= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div/div[4]/div/div/input"))
        )                                                
        self.logger.debug("EditCandidatecurrentcompany located")
        self.soft_assert.soft_assert_true(
            EditCandidatecurrentcompany.is_displayed(), "EditCandidatecurrentcompany visibility"
        )
        EditCandidatecurrentcompany.send_keys("Test Company")
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditCandidatecurrentcompany clicked")

        #Candidate Location.

        EditCandidatelocation= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div/div[5]/div/div/input"))
        )                                                
        self.logger.debug("EditCandidatelocation located")
        self.soft_assert.soft_assert_true(
            EditCandidatelocation.is_displayed(), "EditCandidatelocation visibility"
        )
        EditCandidatelocation.send_keys("Madurai")
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditCandidatelocation clicked")

        #Candidate RemarkforLongList.

        EditCandidateRemarkforLongList= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div/div[6]/div/div/input"))
        )                                                
        self.logger.debug("EditCandidateRemarkforLongList located")
        self.soft_assert.soft_assert_true(
            EditCandidateRemarkforLongList.is_displayed(), "EditCandidateRemarkforLongList visibility"
        )
        EditCandidateRemarkforLongList.send_keys("Madurai")
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("EditCandidatelocation clicked")

        #clickeditpageupdatebutton
 
        clickeditpageupdatebutton= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='rf-careers-custom-btn-primary  btn btn-primary']"))
        )
        self.logger.debug("EditButtonCandidateDetails located")
        self.soft_assert.soft_assert_true(
            clickeditpageupdatebutton.is_displayed(), "clickeditpageupdatebutton visibility"
        )
        clickeditpageupdatebutton.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("clickeditpageupdatebutton clicked")


        #removescenario

        Hover2ndcandidate= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div/div[1]/div/div[3]/table/tbody/tr[2]/td[1]"))
        )
        self.logger.debug("Hover2ndcandidate located")
        self.soft_assert.soft_assert_true(
            Hover2ndcandidate.is_displayed(), "Hover2ndcandidate visibility"
        )
        Hover2ndcandidate.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        editbtnclick2ndcandidate= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div/div[1]/div/div[3]/table/tbody/tr[2]/td[6]/div/button[3]/span"))
        )
        self.logger.debug("editbtnclick2ndcandidate located")
        self.soft_assert.soft_assert_true(
            editbtnclick2ndcandidate.is_displayed(), "editbtnclick2ndcandidate visibility"
        )
        editbtnclick2ndcandidate.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)


        Clicklremovebutton= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='rf-careers-custom-btn-icon rf-remove-candidate-button btn btn-link']"))
        )
        self.logger.debug("Cliclremovebutton located")
        self.soft_assert.soft_assert_true(
            Clicklremovebutton.is_displayed(), "Cliclremovebutton visibility"
        )
        Clicklremovebutton.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        ENTERREMOVE= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@placeholder='Type \"REMOVE\" here']"))
        )
        self.logger.debug("ENTERREMOVE located")
        self.soft_assert.soft_assert_true(
            ENTERREMOVE.is_displayed(), "ENTERREMOVE visibility"
        )
        ENTERREMOVE.send_keys("REMOVE")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        #removecandidatebutton
        removecandidatebutton= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='custom-button save-button']"))
        )
        self.logger.debug("removecandidatebutton located")
        self.soft_assert.soft_assert_true(
            removecandidatebutton.is_displayed(), "removecandidatebutton visibility"
        )
        removecandidatebutton.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)


        #movedown scenario

        Appliedstagehovercandidate= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div/div[1]/div/div[6]/table/tbody/tr[1]/td[2]"))
        )
        self.logger.debug("Appliedstagehovercandidate located")
        self.soft_assert.soft_assert_true(
            Appliedstagehovercandidate.is_displayed(), "Appliedstagehovercandidate visibility"
        )
        Appliedstagehovercandidate.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)


    
        Appliedstagedcandidatemovedown= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='root']/div/div[6]/div/div[2]/div/div/div[1]/div/div[6]/table/tbody/tr[1]/td[6]/div/button[2]/span"))
        )
        self.logger.debug("Appliedstagedcandidatemovedown located")
        self.soft_assert.soft_assert_true(
            Appliedstagedcandidatemovedown.is_displayed(), "Appliedstagedcandidatemovedown visibility"
        )
        Appliedstagedcandidatemovedown.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        # Exporting GSR report to PDF
        self._dismiss_beamer_overlay_if_present()
        gsr_export_pdf = self._find_export_to_pdf("GSR Export to PDF")
        self.logger.debug("GSR Export to PDF located")
        self.soft_assert.soft_assert_true(
            gsr_export_pdf.is_displayed(), "GSR Export to PDF visibility"
        )
        self._safe_click(gsr_export_pdf, "GSR Export to PDF")

        self._dismiss_beamer_overlay_if_present()
        gsr_success_banner = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@class='status-container status-success']")
            )
        )
        self.logger.debug("GSR success status located")
        self.soft_assert.soft_assert_true(
            gsr_success_banner.is_displayed(), "GSR success message visibility"
        )
        gsr_confirmation_text = (gsr_success_banner.text or "").strip()
        self.logger.info("GSR confirmation: %s", gsr_confirmation_text)
        self.soft_assert.soft_assert_true(
            bool(gsr_confirmation_text), "GSR success banner must have non-empty text"
        )
        self._safe_click(gsr_success_banner, "GSR success banner")
        time.sleep(REPORT_PDF_EXPORT_GRACE_SEC)

        gsr_back = self._find_generate_search_summary_back("GSR export page back")
        self.logger.debug("GSR page back button located")
        self.soft_assert.soft_assert_true(gsr_back.is_displayed(), "GSR back button visibility")
        self._safe_click(gsr_back, "GSR export page back")
        time.sleep(5)

        # Unsaved-changes back confirmation (if shown)
        try:
            backunsaved_box = WebDriverWait(self.driver, 4).until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//input[@placeholder='Type BACK here']")
                )
            )
            backunsaved_box.send_keys("BACK")
            time.sleep(0.5)
            backsavebtnclick = self.driver.find_element(
                By.XPATH, "//button[@class='custom-button back-btn']"
            )
            backsavebtnclick.click()
            time.sleep(AFTER_CLICK_WAIT_SEC)
            time.sleep(0.5)
        except (TimeoutException, NoSuchElementException):
            self.logger.info("No unsaved back confirmation; continuing")

        generate_summary_back = self._find_generate_search_summary_back(
            "Generate summary page back"
        )
        self.logger.debug("Generate summary page back button located")
        self.soft_assert.soft_assert_true(
            generate_summary_back.is_displayed(), "Generate summary back button visibility"
        )
        self._safe_click(generate_summary_back, "Generate summary page back")
        time.sleep(0.5)


        #JPR Report

        #three dots 

        job_click_three_dots = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@class='job-action-dropdown-container dropdown']")
            )
        )
        self.logger.debug("Job three-dots menu (JPR) located")
        self.soft_assert.soft_assert_true(
            job_click_three_dots.is_displayed(), "Job three-dots menu visibility (JPR)"
        )
        job_click_three_dots.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Job three-dots menu clicked for JPR")

        # Search Progress Report (JPR)
        click_search_progress_report = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[text()= 'Search Progress Report']")
            )
        )
        self.logger.debug("Search Progress Report action located")
        self.soft_assert.soft_assert_true(
            click_search_progress_report.is_displayed(), "Search Progress Report visibility"
        )
        click_search_progress_report.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        self.logger.info("Search Progress Report clicked")


        #Clickgeneratereport 

        self._dismiss_beamer_overlay_if_present()
        jpr_generate_report = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[text()='Generate Report']"))
        )
        self.logger.debug("JPR Generate Report button located")
        self.soft_assert.soft_assert_true(
            jpr_generate_report.is_displayed(), "JPR Generate Report visibility"
        )
        self._safe_click(jpr_generate_report, "JPR Generate Report")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        # Scroll into shortlistedcandidate
        element = self.driver.find_element(
            By.XPATH,
            "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[1]/tbody/tr/td[2]",
        )
        self.driver.execute_script("arguments[0].scrollIntoView();", element)
        time.sleep(AFTER_CLICK_WAIT_SEC)



       #editcandidate details

       #candidateheader

        jpr_candidateheader = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/thead/tr/th[1]"))
        )
        self.logger.debug("jpr_candidateheader button located")
        self.soft_assert.soft_assert_true(
            jpr_candidateheader.is_displayed(), "jpr_candidateheader visibility"
        )
        self._safe_click(jpr_candidateheader, "jpr_candidateheader")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        #candidateheaderedit


        jpr_candidateheaderedit = self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/thead/tr/th[1]/div/div/button/span"))
        )
        self.logger.debug("jpr_candidateheaderedit button located")
        self.soft_assert.soft_assert_true(
            jpr_candidateheaderedit.is_displayed(), "jpr_candidateheaderedit button visibility"
        )
        self._safe_click(jpr_candidateheaderedit, "jpr_candidateheaderedit")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        #candidateheadereditupdate 

        jpr_candidateheaderentersometext = self.wait_long.until(
            EC.element_to_be_clickable((By.XPATH, "//textarea[@id='header-text-input']"))
        )
        self.logger.debug("jpr_candidateheaderentersometext located")
        self.soft_assert.soft_assert_true(
            jpr_candidateheaderentersometext.is_displayed(), "jpr_candidateheaderentersometext visibility"
        )
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center'});", jpr_candidateheaderentersometext
        )
        time.sleep(0.2)
        try:
            jpr_candidateheaderentersometext.click()
        except Exception:
            self.driver.execute_script("arguments[0].click();", jpr_candidateheaderentersometext)
        jpr_candidateheaderentersometext.send_keys(Keys.SPACE)
        jpr_candidateheaderentersometext.send_keys("Updated")
        time.sleep(AFTER_CLICK_WAIT_SEC)


        #candidateheaderedfinalclickupdate


        candidateheaderedfinalclickupdate= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='rf-careers-custom-btn-primary  btn btn-primary']"))
        )
        self.logger.debug("candidateheaderedfinalclickupdate located")
        self.soft_assert.soft_assert_true(
            candidateheaderedfinalclickupdate.is_displayed(), "candidateheaderedfinalclickupdate visibility"
        )
        candidateheaderedfinalclickupdate.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)
        


        #update experience


        candidateexperiencehover= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/tbody/tr[1]/td[2]"))
        )
        self.logger.debug("candidateexperiencehover located")
        self.soft_assert.soft_assert_true(
            candidateexperiencehover.is_displayed(), "candidateheaderedfinalclickupdate visibility"
        )
        candidateexperiencehover.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        

        candidateexperiencehovereditbtnclick= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/tbody/tr[1]/td[2]/div/div/button"))
        )
        self.logger.debug("candidateexperiencehovereditbtnclick located")
        self.soft_assert.soft_assert_true(
            candidateexperiencehovereditbtnclick.is_displayed(), "candidateexperiencehovereditbtnclick visibility"
        )
        candidateexperiencehovereditbtnclick.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)


        addexperience= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='custom-button add-experience-btn']"))
        )
        self.logger.debug("addexperience located")
        self.soft_assert.soft_assert_true(
            addexperience.is_displayed(), "candidateexperiencehovereditbtnclick visibility"
        )
        addexperience.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

       
        # IDs like company-name-exp-1777… are generated per session; match by stable prefix
        Addcompanyname = self.wait_long.until(
            EC.element_to_be_clickable(
                (By.XPATH, "//textarea[contains(@id, 'company-name-exp')]")
            )
        )
        self.logger.debug("Addcompanyname located")
        self.soft_assert.soft_assert_true(
            Addcompanyname.is_displayed(), "Addcompanyname visibility"
        )
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center'});", Addcompanyname
        )
        time.sleep(0.2)
        Addcompanyname.send_keys("Test Company")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        Addcompanydetails = self.wait_long.until(
            EC.element_to_be_clickable(
                (By.XPATH, "//textarea[contains(@id, 'details-exp')]")
            )
        )
        self.logger.debug("Addcompanydetails located")
        self.soft_assert.soft_assert_true(
            Addcompanydetails.is_displayed(), "Addcompanydetails visibility"
        )
        Addcompanydetails.send_keys("Test Company details")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        UpdateExperience= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='rf-careers-custom-btn-primary  btn btn-primary']"))
        )
        self.logger.debug("UpdateExperience located")
        self.soft_assert.soft_assert_true(
            UpdateExperience.is_displayed(), "UpdateExperience visibility"
        )
        UpdateExperience.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        Hoverdetails= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/tbody/tr[1]/td[3]"))
        )
        self.logger.debug("Hoverdetails located")
        self.soft_assert.soft_assert_true(
            Hoverdetails.is_displayed(), "Hoverdetails visibility"
        )
        Hoverdetails.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        
        Clickedit= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//*[@id='floating-panel-main']/div/div[1]/div[5]/div[1]/div/table[2]/tbody/tr[1]/td[3]/div/div/button"))
        )
        self.logger.debug("Clickedit located")
        self.soft_assert.soft_assert_true(
            Clickedit.is_displayed(), "Clickedit visibility"
        )
        Clickedit.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)


        CurrentTitleedit= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//textarea[@id='field-value-0']"))
        )
        self.logger.debug("CurrentTitleedit located")
        self.soft_assert.soft_assert_true(
            CurrentTitleedit.is_displayed(), "CurrentTitleedit visibility"
        )
        CurrentTitleedit.send_keys("Test Current Title")
        time.sleep(AFTER_CLICK_WAIT_SEC)

        Locationedit= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//textarea[@id='field-value-1']"))
        )
        self.logger.debug("Locationedit located")
        self.soft_assert.soft_assert_true(
            Locationedit.is_displayed(), "Locationedit visibility"
        )
        Locationedit.send_keys("Test Location")
        time.sleep(AFTER_CLICK_WAIT_SEC)


        DetailsUpdatebuttonclick= self.wait.until(
            EC.visibility_of_element_located((By.XPATH, "//button[@class='rf-careers-custom-btn-primary  btn btn-primary']"))
        )
        self.logger.debug("DetailsUpdatebuttonclick located")
        self.soft_assert.soft_assert_true(
            DetailsUpdatebuttonclick.is_displayed(), "DetailsUpdatebuttonclick visibility"
        )
        self.soft_assert.soft_assert_true(
            DetailsUpdatebuttonclick.is_enabled(), "DetailsUpdatebuttonclick must be enabled before click"
        )
        DetailsUpdatebuttonclick.click()
        time.sleep(AFTER_CLICK_WAIT_SEC)

        
        #export pdf
        self._dismiss_beamer_overlay_if_present()

        jpr_export_pdf = self._find_export_to_pdf("JPR Export to PDF")
        self.logger.debug("JPR Export to PDF located")
        self.soft_assert.soft_assert_true(
            jpr_export_pdf.is_displayed(), "JPR Export to PDF visibility"
        )
        self._safe_click(jpr_export_pdf, "JPR Export to PDF")

        self._dismiss_beamer_overlay_if_present()
        jpr_success_banner = self.wait.until(
            EC.visibility_of_element_located(
                (By.XPATH, "//*[@class='status-container status-success']")
            )
        )
        self.logger.debug("JPR success status located")
        self.soft_assert.soft_assert_true(
            jpr_success_banner.is_displayed(), "JPR success message visibility"
        )
        jpr_confirmation_text = (jpr_success_banner.text or "").strip()
        self.logger.info("JPR confirmation: %s", jpr_confirmation_text)
        self.soft_assert.soft_assert_true(
            bool(jpr_confirmation_text), "JPR success banner must have non-empty text"
        )
        self._safe_click(jpr_success_banner, "JPR success banner")
        time.sleep(REPORT_PDF_EXPORT_GRACE_SEC)
        self._logout()

    def _logout(self):
        """Open profile menu and sign out (uses the same WebDriver as the test)."""
        self.logger.info("Logging out: opening profile, then Logout")
        self._dismiss_floating_panel_jpr_if_open()
        self._dismiss_beamer_overlay_if_present()
        w = WebDriverWait(self.driver, 20)
        # Same header locator as the start of JPRandGSR_Reports; overlay can block "clickable".
        try:
            profile_button = w.until(
                EC.element_to_be_clickable((By.XPATH, HEADER_PROFILE_XPATH))
            )
        except TimeoutException:
            self.logger.info(
                "Header profile not yet clickable; waiting for visible element (logout)"
            )
            w2 = WebDriverWait(self.driver, 15)
            profile_button = w2.until(
                EC.visibility_of_element_located((By.XPATH, HEADER_PROFILE_XPATH))
            )
        self.soft_assert.soft_assert_true(
            profile_button.is_displayed(), "Profile control visible (logout)"
        )
        self._safe_click(profile_button, "header profile (logout)", prefer_js=True)

        logout_button = w.until(
            EC.element_to_be_clickable((By.XPATH, "//*[@class='logout-text']"))
        )
        self.soft_assert.soft_assert_true(
            logout_button.is_displayed(), "Logout control visible"
        )
        self._safe_click(logout_button, "Logout", prefer_js=True)
        self.logger.info("Logout control clicked")

    def tearDown(self):
        """Close the browser after each test"""
        tlog = getattr(self, "logger", None) or logging.getLogger(f"{LOG_NAME}.TestAssertions")
        if hasattr(self, "soft_assert") and self.soft_assert.get_error_count() > 0:
            tlog.warning(
                "Teardown with %d open soft-assert error(s) (e.g. failed before assert_all). "
                "Review logs above.",
                self.soft_assert.get_error_count(),
            )
        if hasattr(self, 'driver') and self.driver:
            tlog.info("Closing browser")
            self.driver.quit()
            tlog.info("Browser closed successfully")


if __name__ == '__main__':
    unittest.main()
