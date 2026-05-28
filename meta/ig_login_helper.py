import os
import sys
import logging

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

try:
    from selenium import webdriver
except Exception as exc:
    raise SystemExit(f"Selenium no disponible: {exc}")

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "ig_login_helper.log")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

PROFILE_DIR = os.getenv("IG_SELENIUM_PROFILE_DIR", "")


def main():
    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    if PROFILE_DIR:
        options.add_argument(f"--user-data-dir={PROFILE_DIR}")

    driver = webdriver.Chrome(options=options)
    logger.info("Abriendo Instagram para login manual...")
    driver.get("https://www.instagram.com/")
    logger.info("Cuando termines de loguearte, presiona Enter en esta consola.")
    try:
        input()
    finally:
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
