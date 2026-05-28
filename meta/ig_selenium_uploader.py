import os
import sys
import time
import logging
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import requests
from utils.file_manager import load_json, save_json
from utils.logging_setup import configure_logger

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
except Exception as exc:
    raise SystemExit(f"Selenium no disponible: {exc}")

DATA_PATH = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "ig_selenium_uploader.log")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

PENDING_PATH = os.path.join(DATA_PATH, "ig_pending_uploads.json")
MEDIA_DIR = os.path.join(DATA_PATH, "ig_pending_media")
REQUEST_TIMEOUT = int(os.getenv("IG_SELENIUM_DOWNLOAD_TIMEOUT", "30"))
PROFILE_DIR = os.getenv("IG_SELENIUM_PROFILE_DIR", "")


def _load_pending():
    if not os.path.exists(PENDING_PATH):
        logger.info("No hay pendientes en %s", PENDING_PATH)
        return []
    data = load_json(PENDING_PATH, default={})
    if not isinstance(data, dict):
        logger.warning("Pendientes invalidos en %s", PENDING_PATH)
        return []
    pending = data.get("pending", [])
    return pending if isinstance(pending, list) else []


def _save_pending(pending):
    payload = {
        "reason": "selenium_retry",
        "created_at": int(time.time()),
        "count": len(pending),
        "pending": pending,
    }
    save_json(PENDING_PATH, payload)


def _download_images(post):
    os.makedirs(MEDIA_DIR, exist_ok=True)
    post_dir = os.path.join(MEDIA_DIR, post["ig_key"])
    os.makedirs(post_dir, exist_ok=True)
    paths = []
    for idx, url in enumerate(post.get("imagenes", []), start=1):
        filename = f"{idx:02d}.jpg"
        path = os.path.join(post_dir, filename)
        try:
            resp = requests.get(url, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            with open(path, "wb") as f:
                f.write(resp.content)
            paths.append(path)
        except Exception as exc:
            logger.warning("No se pudo descargar %s: %s", url, exc)
    return paths


def _find_create_button(driver):
    selectors = [
        "//*[contains(@aria-label,'New post')]",
        "//*[contains(@aria-label,'Create')]",
        "//*[contains(@aria-label,'Crear')]",
        "//*[contains(@aria-label,'Nueva public')]",
    ]
    for sel in selectors:
        try:
            return driver.find_element(By.XPATH, sel)
        except Exception:
            continue
    return None


def _click_button_with_text(driver, texts, timeout=20):
    for text in texts:
        try:
            btn = WebDriverWait(driver, timeout).until(
                EC.element_to_be_clickable((By.XPATH, f"//div[@role='button' and contains(., '{text}')]"))
            )
            btn.click()
            return True
        except Exception:
            continue
    return False


def _wait_for_login(driver, timeout=300):
    start = time.time()
    while time.time() - start < timeout:
        if _find_create_button(driver):
            return True
        time.sleep(2)
    return False


def _upload_post(driver, post, image_paths):
    create_btn = _find_create_button(driver)
    if not create_btn:
        raise RuntimeError("No se encontro el boton de crear post.")
    create_btn.click()

    file_input = WebDriverWait(driver, 30).until(
        EC.presence_of_element_located((By.XPATH, "//input[@type='file']"))
    )
    file_input.send_keys("\n".join(image_paths))

    _click_button_with_text(driver, ["Next", "Siguiente"], timeout=30)
    _click_button_with_text(driver, ["Next", "Siguiente"], timeout=30)

    caption_box = WebDriverWait(driver, 30).until(
        EC.presence_of_element_located((By.XPATH, "//div[@role='textbox']"))
    )
    caption_box.click()
    caption_box.send_keys(post.get("caption", ""))

    _click_button_with_text(driver, ["Share", "Compartir"], timeout=30)
    time.sleep(10)


def main():
    pending = _load_pending()
    if not pending:
        logger.info("Sin pendientes para procesar.")
        return

    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    if PROFILE_DIR:
        options.add_argument(f"--user-data-dir={PROFILE_DIR}")
    driver = webdriver.Chrome(options=options)

    try:
        driver.get("https://www.instagram.com/")
        if not _wait_for_login(driver):
            logger.error("No se detecto login. Inicia sesion y reintenta.")
            return

        restantes = []
        for post in pending:
            image_paths = _download_images(post)
            if not image_paths:
                logger.warning("Sin imagenes descargadas para %s", post.get("ig_key"))
                restantes.append(post)
                continue
            try:
                _upload_post(driver, post, image_paths)
                logger.info("Post enviado (selenium): %s", post.get("ig_key"))
            except Exception as exc:
                logger.warning("Fallo selenium para %s: %s", post.get("ig_key"), exc)
                restantes.append(post)

        _save_pending(restantes)

    finally:
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
