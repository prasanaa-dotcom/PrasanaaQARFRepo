from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.wait import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager
import time, os, logging, re
from datetime import datetime

class SoftAssert:
    def __init__(self, logger):
        self.errors, self.logger = [], logger
        self.assertion_count = self.passed_count = self.failed_count = 0
    
    def soft_assert(self, condition, message, error_details=None):
        self.assertion_count += 1
        if condition:
            self.passed_count += 1
            self.logger.info(f"✓ PASSED: {message}")
            return True
        else:
            self.failed_count += 1
            error_msg = f"✗ FAILED: {message}" + (f" | {error_details}" if error_details else "")
            self.errors.append(error_msg)
            self.logger.error(error_msg)
            return False
    
    def find_element(self, driver, locator, name, timeout=10, clickable=False):
        try:
            wait = WebDriverWait(driver, timeout)
            element = wait.until(EC.element_to_be_clickable(locator) if clickable else EC.visibility_of_element_located(locator))
            self.soft_assert(True, f"{name} is {'clickable' if clickable else 'visible'}")
            return element
        except Exception as e:
            self.soft_assert(False, f"{name} should be {'clickable' if clickable else 'visible'}", str(e))
            return None
    
    def assert_all(self):
        self.logger.info(f"SUMMARY: {self.passed_count}/{self.assertion_count} passed")
        if self.errors:
            summary = f"{self.failed_count} out of {self.assertion_count} assertions failed"
            self.logger.error(summary)
            raise AssertionError(f"{summary}\n" + "\n".join(self.errors))
        self.logger.info("✓ ALL ASSERTIONS PASSED!")
        return True

class CareersPageAutomation:
    def __init__(self):
        self.logger = self.setup_logging()
        self.soft_assert = SoftAssert(self.logger)
        self.driver = None
        self.target_url = "https://recruiterflow.com/rfcareers/jobs#menu"
        
        # Social media configurations
        self.social_config = {
            'LinkedIn': {'xpath': "//div[@class='icon-wrap social-icon-image linkedin-icon']", 'src': 'https://d30417wqrqt2r9.cloudfront.net/static/css/rf-icons/linked-in-icon.svg', 'enhanced': True},
            'Facebook': {'xpath': "//div[@class='icon-wrap social-icon-image facebook-icon']", 'src': 'https://d30417wqrqt2r9.cloudfront.net/static/css/rf-icons/facebook-icon.svg', 'enhanced': False},
            'Twitter': {'xpath': "//div[@class='icon-wrap social-icon-image twitter-icon']", 'src': 'https://d30417wqrqt2r9.cloudfront.net/static/css/rf-icons/x-twitter-icon.svg', 'enhanced': False}
        }
    
    def setup_logging(self):
        os.makedirs('logs', exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_filename = f'logs/careers_automation_{timestamp}.log'
        
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s',
            handlers=[logging.FileHandler(log_filename, encoding='utf-8'), logging.StreamHandler()]
        )
        
        logger = logging.getLogger(__name__)
        logger.info(f"Logging initialized. Log file: {log_filename}")
        return logger
    
    def initialize_driver(self):
        try:
            options = Options()
            options.add_argument("--start-maximized")
            self.driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
            return self.soft_assert.soft_assert(True, "ChromeDriver initialized successfully")
        except Exception as e:
            return self.soft_assert.soft_assert(False, "ChromeDriver initialization failed", str(e))
    
    def navigate_to_site(self):
        try:
            self.driver.get(self.target_url)
            self.logger.info(f"Navigated to: {self.target_url} | Title: {self.driver.title}")
            return self.soft_assert.soft_assert(True, f"Navigation to {self.target_url} successful")
        except Exception as e:
            return self.soft_assert.soft_assert(False, f"Navigation to {self.target_url} failed", str(e))
    
    def click_apply_for_job(self):
        apply_button = self.soft_assert.find_element(self.driver, (By.XPATH, "//*[@id='rf-jobs-list']/div/div[2]/span"), "Apply for Job button")
        if apply_button:
            try:
                apply_button.click()
                return self.soft_assert.soft_assert(True, "Apply for Job button clicked successfully")
            except Exception as e:
                return self.soft_assert.soft_assert(False, "Apply for Job button click failed", str(e))
        return False

    def validate_social_media_icons(self):
        validation_success = True
        for name, config in self.social_config.items():
            try:
                # Visible UI is the wrapper div; the lazy-load <img> may exist but not be "displayed"
                # (same xpath as test_social_icon — matches what users see and click).
                wrapper = self.soft_assert.find_element(
                    self.driver, (By.XPATH, config['xpath']), f"{name} icon"
                )
                if not wrapper:
                    validation_success = False
                    continue

                try:
                    img = wrapper.find_element(By.XPATH, f".//*[@data-src='{config['src']}']")
                except Exception:
                    try:
                        img = self.driver.find_element(
                            By.XPATH, f"//*[@data-src='{config['src']}']"
                        )
                    except Exception as inner_e:
                        self.soft_assert.soft_assert(
                            False,
                            f"{name} icon node with expected data-src",
                            str(inner_e),
                        )
                        validation_success = False
                        continue

                actual_src = img.get_attribute("data-src")
                src_match = self.soft_assert.soft_assert(
                    actual_src == config["src"],
                    f"{name} icon data-src should match",
                    f"Expected: {config['src']}, Actual: {actual_src}",
                )

                if src_match:
                    print(f"{name} Image\nImage Source: {actual_src}")
                    self.logger.info(f"{name} icon validation successful")
                else:
                    validation_success = False

            except Exception as e:
                self.soft_assert.soft_assert(False, f"{name} icon validation failed", str(e))
                validation_success = False

        return self.soft_assert.soft_assert(
            validation_success,
            "All social media icons validated" if validation_success else "Social media icon validation had errors",
        )
    
    def test_social_icon(self, name, config):
        icon = self.soft_assert.find_element(self.driver, (By.XPATH, config['xpath']), f"{name} icon")
        if not icon:
            return False
            
        try:
            initial_windows = len(self.driver.window_handles)
            icon.click()
            self.soft_assert.soft_assert(True, f"{name} icon clicked successfully")
            
            # Wait for new window
            if config['enhanced']:
                try:
                    WebDriverWait(self.driver, 10).until(EC.new_window_is_opened(self.driver.window_handles))
                except TimeoutException:
                    WebDriverWait(self.driver, 5).until(lambda driver: len(driver.window_handles) > initial_windows)
            else:
                # Wait for new window to open
                WebDriverWait(self.driver, 5).until(lambda driver: len(driver.window_handles) > initial_windows)
            
            new_windows = len(self.driver.window_handles)
            return self.soft_assert.soft_assert(new_windows > initial_windows, f"New window opened for {name}", f"Windows: {initial_windows} -> {new_windows}")
            
        except Exception as e:
            return self.soft_assert.soft_assert(False, f"{name} icon click failed", str(e))
    
    def close_popup_windows(self):
        main_window = self.driver.current_window_handle
        popups = [h for h in self.driver.window_handles if h != main_window]
        
        for i, handle in enumerate(popups, 1):
            try:
                self.driver.switch_to.window(handle)
                popup_url = self.driver.current_url
                self.logger.info(f"Closing popup {i}/{len(popups)}: {popup_url}")
                # Wait for page to be ready before closing
                WebDriverWait(self.driver, 5).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
                self.driver.close()
            except Exception as e:
                self.logger.error(f"Error closing popup {i}: {str(e)}")
        
        # Return to main window
        if main_window in self.driver.window_handles:
            self.driver.switch_to.window(main_window)
            # Wait for main window to be ready
            WebDriverWait(self.driver, 5).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
    
    def test_all_social_icons(self):
        all_ok = True
        for name, config in self.social_config.items():
            ok = self.test_social_icon(name, config)
            all_ok = all_ok and ok
            try:
                self.close_popup_windows()
            except Exception as e:
                self.logger.error(f"Error closing popups after {name}: {e}")
        return self.soft_assert.soft_assert(
            all_ok,
            "All social icon window tests passed" if all_ok else "One or more social icon window tests failed",
        )
    
    def cleanup(self):
        try:
            if self.driver:
                self.driver.quit()
                self.soft_assert.soft_assert(True, "Browser closed successfully")
        except Exception as e:
            self.soft_assert.soft_assert(False, "Browser cleanup failed", str(e))
    
    def run_automation(self):
        try:
            # Execute workflow steps
            steps = [
                ("Initialize driver", self.initialize_driver),
                ("Navigate to site", self.navigate_to_site),
                ("Click apply for job", self.click_apply_for_job),
                ("Validate social media icons", self.validate_social_media_icons),
                ("Test all social icons", self.test_all_social_icons)
            ]
            
            for step_name, step_func in steps:
                self.logger.info(f"Executing: {step_name}")
                if not step_func():
                    self.logger.error(f"Failed at: {step_name}")
                    return False
            
            return True
            
        except Exception as e:
            return self.soft_assert.soft_assert(False, "Automation encountered unexpected error", str(e))
        finally:
            self.cleanup()
    
    def finalize_results(self):
        try:
            self.soft_assert.assert_all()
            self.logger.info("🎉 AUTOMATION COMPLETED SUCCESSFULLY!")
            return True
        except AssertionError as e:
            self.logger.error("❌ AUTOMATION COMPLETED WITH FAILURES")
            self.logger.error(str(e))
            return False

def main():
    automation = CareersPageAutomation()
    success = automation.run_automation()
    test_passed = automation.finalize_results()
    
    if not success or not test_passed:
        exit(1)

if __name__ == "__main__":
    main()