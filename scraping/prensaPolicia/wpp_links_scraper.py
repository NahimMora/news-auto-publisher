import os
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

from meta.wpp_client import WhatsAppClient
from .url_utils import canonicalize_url, extract_urls_from_text, is_facebook_url


def _build_driver(profile_dir):
    options = Options()
    options.add_argument(f"--user-data-dir={profile_dir}")
    options.add_argument("--profile-directory=Default")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-notifications")
    options.add_argument("--start-maximized")
    options.add_argument("--lang=es")
    options.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    prefs = {
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
        "profile.default_content_setting_values.notifications": 2,
    }
    options.add_experimental_option("prefs", prefs)

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"},
    )
    return driver


def _extract_facebook_links(messages):
    dedupe = set()
    links = []

    for msg in messages:
        raw_links = []
        raw_links.extend(msg.get("links", []))
        raw_links.extend(extract_urls_from_text(msg.get("text", "")))

        for raw in raw_links:
            canonical = canonicalize_url(raw)
            if not canonical or not is_facebook_url(canonical):
                continue
            if canonical in dedupe:
                continue
            dedupe.add(canonical)
            links.append(canonical)

    return links


def scrap_links_from_wpp_group(group_name, limit_messages=20, max_scrolls=8):
    """
    Lee los ultimos mensajes del grupo y extrae links de Facebook sin repetir.
    """
    profile = os.getenv("WPP_SOURCE_PROFILE_DIR", os.path.join(os.path.expanduser("~"), "social_media_session"))
    Path(profile).mkdir(parents=True, exist_ok=True)

    login_timeout = int(os.getenv("WPP_SOURCE_LOGIN_TIMEOUT", "180"))

    result = {
        "ok": False,
        "links": [],
        "messages_read": 0,
        "messages": [],
        "group": group_name,
        "error": None,
    }

    driver = None
    try:
        driver = _build_driver(profile)
        client = WhatsAppClient(driver)

        if not client.iniciar(timeout=login_timeout):
            result["error"] = "no_login"
            return result

        if not client.buscar_chat(group_name):
            result["error"] = "chat_not_found"
            return result

        time.sleep(1.5)
        messages = client.obtener_ultimos_mensajes(
            limite=limit_messages,
            incluir_salientes=True,
            max_scrolls=max_scrolls,
        )

        result["messages_read"] = len(messages)
        result["messages"] = messages
        result["links"] = _extract_facebook_links(messages)
        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = str(exc)
        return result
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
