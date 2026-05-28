import base64
import json
import logging
import os
import socket
import sys
import threading
import time
import re
from urllib.parse import unquote

import requests
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

load_dotenv()

GITHUB_REPO = os.getenv("GITHUB_REPO")
GITHUB_PAT = os.getenv("GITHUB_PAT")
GITHUB_PATH_WIX = os.getenv("GITHUB_PATH_WIX", "wix_token.json")
_WIX_PATH_DIR = os.path.dirname(GITHUB_PATH_WIX)
if _WIX_PATH_DIR:
    GITHUB_PATH_WIX_DASH = f"{_WIX_PATH_DIR}/wix_dashboard_token.json"
else:
    GITHUB_PATH_WIX_DASH = "wix_dashboard_token.json"

DEFAULT_WIX_BLOG_POSTS_URL = "https://manage.wix.com/dashboard/c8025d27-e22e-4a71-80de-3463ed84cd4d/blog/posts"
WIX_DASHBOARD_BLOG_POSTS_URL = os.getenv("WIX_DASHBOARD_BLOG_POSTS_URL", DEFAULT_WIX_BLOG_POSTS_URL)

PROFILE_DIR = os.path.join(BASE_DIR, "wix_dashboard_profile")

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "wix_dashboard_token_manager.log")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

REQUEST_TIMEOUT = int(os.getenv("WIX_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("WIX_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("WIX_REQUEST_RETRY_SLEEP", "3"))

REFRESH_MARGIN_SECONDS = 5 * 60
DASH_TOKEN_TTL_SECONDS = 3 * 60 * 60
CAPTURE_TIMEOUT_SECONDS = int(os.getenv("WIX_DASH_CAPTURE_TIMEOUT", "420"))

_REFRESH_LOCK = threading.Lock()


def _require_env():
    missing = []
    if not GITHUB_REPO:
        missing.append("GITHUB_REPO")
    if not GITHUB_PAT:
        missing.append("GITHUB_PAT")
    if missing:
        raise Exception(f"Faltan variables de entorno: {', '.join(missing)}")


def _request(method, url, **kwargs):
    for attempt in range(1, RETRY_COUNT + 1):
        try:
            resp = requests.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
        except requests.RequestException as exc:
            logger.warning("HTTP error %s/%s: %s", attempt, RETRY_COUNT, exc)
            time.sleep(RETRY_SLEEP)
            continue

        if resp.status_code in (429, 500, 502, 503, 504):
            logger.warning("HTTP %s intento %s/%s", resp.status_code, attempt, RETRY_COUNT)
            time.sleep(RETRY_SLEEP)
            continue

        return resp

    return None


def github_get_file(repo, path, token):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"token {token}"}

    response = _request("GET", url, headers=headers)
    if response is None:
        raise Exception("Sin respuesta de GitHub")

    if response.status_code == 404:
        logger.info("Archivo %s no existe en GitHub, se creara uno nuevo", path)
        return {}, None

    if response.status_code != 200:
        raise Exception(f"Error fetching file (status {response.status_code}): {response.text}")

    raw = response.json()
    content = raw.get("content", "")
    sha = raw.get("sha")
    decoded = base64.b64decode(content).decode("utf-8")
    return json.loads(decoded), sha


def github_put_file(repo, path, token, content_dict, sha=None):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"token {token}"}

    encoded = base64.b64encode(
        json.dumps(content_dict, indent=4, ensure_ascii=False).encode("utf-8")
    ).decode("utf-8")

    payload = {
        "message": "update wix dashboard token",
        "content": encoded,
    }
    if sha:
        payload["sha"] = sha

    response = _request("PUT", url, headers=headers, json=payload)
    if response is None:
        raise Exception("Sin respuesta de GitHub")

    if response.status_code == 409:
        logger.warning("Conflicto detectado, resolviendo merge automatico...")
        remote_content, remote_sha = github_get_file(repo, path, token)
        merged = {**remote_content, **content_dict}
        return github_put_file(repo, path, token, merged, remote_sha)

    if response.status_code not in (200, 201):
        raise Exception(f"Error uploading file (status {response.status_code}): {response.text}")

    logger.info("Archivo dashboard token guardado en GitHub correctamente")
    return response.json()["content"]["sha"]


def load_dashboard_token():
    _require_env()
    return github_get_file(GITHUB_REPO, GITHUB_PATH_WIX_DASH, GITHUB_PAT)


def save_dashboard_token(token_data, sha):
    _require_env()
    return github_put_file(GITHUB_REPO, GITHUB_PATH_WIX_DASH, GITHUB_PAT, token_data, sha)


def _token_valid(token_data):
    if not token_data:
        return False
    required = ("authorization", "xsrf_token", "expires_at")
    if any(key not in token_data for key in required):
        return False
    try:
        return int(token_data["expires_at"]) > int(time.time()) + REFRESH_MARGIN_SECONDS
    except Exception:
        return False


def _extract_tokens_with_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise Exception(f"Playwright no disponible para refrescar dashboard token: {exc}")

    os.makedirs(PROFILE_DIR, exist_ok=True)
    captured = {}

    def _read_headers(request):
        headers = {}
        try:
            if hasattr(request, "all_headers"):
                headers = request.all_headers() or {}
            else:
                headers = getattr(request, "headers", {}) or {}
        except Exception:
            headers = getattr(request, "headers", {}) or {}
        return {str(k).lower(): str(v) for k, v in headers.items()}

    def _capture_from_request(request):
        try:
            if "manage.wix.com" not in request.url:
                return
            headers = _read_headers(request)
            auth = headers.get("authorization")
            xsrf = headers.get("x-xsrf-token") or headers.get("x-csrf-token")
            if auth and not captured.get("authorization"):
                captured["authorization"] = auth
            if xsrf and not captured.get("xsrf_token"):
                captured["xsrf_token"] = xsrf
        except Exception:
            return

    def _capture_xsrf_from_cookies(context):
        if captured.get("xsrf_token"):
            return
        try:
            cookies = context.cookies("https://manage.wix.com")
        except Exception:
            return
        for cookie in cookies:
            name = str(cookie.get("name", "")).lower()
            if name in ("xsrf-token", "x-xsrf-token", "xsrftoken"):
                value = str(cookie.get("value", "")).strip()
                if value:
                    captured["xsrf_token"] = unquote(value)
                    return

    def _capture_auth_from_storage(page):
        if captured.get("authorization"):
            return
        try:
            data = page.evaluate(
                """
                () => {
                    const out = [];
                    const collect = (storage) => {
                        try {
                            for (let i = 0; i < storage.length; i++) {
                                const k = storage.key(i);
                                out.push(`${k}=${storage.getItem(k)}`);
                            }
                        } catch (_) {}
                    };
                    collect(window.localStorage);
                    collect(window.sessionStorage);
                    return out;
                }
                """
            )
        except Exception:
            return

        bearer_re = re.compile(r"Bearer\\s+[^\\s\\\"']{20,}")
        jwt_re = re.compile(r"eyJ[a-zA-Z0-9_\\-]+\\.[a-zA-Z0-9_\\-]+\\.[a-zA-Z0-9_\\-]+")
        for item in data or []:
            text = str(item)
            match = bearer_re.search(text)
            if match:
                captured["authorization"] = match.group(0)
                return
            jwt = jwt_re.search(text)
            if jwt:
                captured["authorization"] = f"Bearer {jwt.group(0)}"
                return

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            headless=False,
        )
        try:
            context.on("request", _capture_from_request)
            context.on("response", lambda resp: _capture_from_request(resp.request))
            page = context.new_page()
            logger.info("Abriendo Wix Dashboard URL: %s", WIX_DASHBOARD_BLOG_POSTS_URL)
            page.goto(WIX_DASHBOARD_BLOG_POSTS_URL, wait_until="domcontentloaded", timeout=120000)
            logger.info("Esperando captura de tokens en Wix Dashboard (timeout: %ss)", CAPTURE_TIMEOUT_SECONDS)
            deadline = time.time() + CAPTURE_TIMEOUT_SECONDS
            while time.time() < deadline:
                _capture_xsrf_from_cookies(context)
                _capture_auth_from_storage(page)
                if captured.get("authorization") and captured.get("xsrf_token"):
                    return captured["authorization"], captured["xsrf_token"]
                page.wait_for_timeout(500)
        finally:
            context.close()

    raise Exception("No se pudieron capturar authorization/x-xsrf-token desde Wix Dashboard")


def get_dashboard_tokens():
    token_data, sha = load_dashboard_token()
    if _token_valid(token_data):
        return {
            "authorization": token_data["authorization"],
            "xsrf_token": token_data["xsrf_token"],
        }

    with _REFRESH_LOCK:
        latest_data, latest_sha = load_dashboard_token()
        if _token_valid(latest_data):
            return {
                "authorization": latest_data["authorization"],
                "xsrf_token": latest_data["xsrf_token"],
            }

        logger.info("Refrescando dashboard tokens de Wix")
        authorization, xsrf_token = _extract_tokens_with_playwright()
        now = int(time.time())
        refreshed = {
            "authorization": authorization,
            "xsrf_token": xsrf_token,
            "expires_at": now + DASH_TOKEN_TTL_SECONDS,
            "refreshed_at": now,
            "updated_by": socket.gethostname(),
        }
        save_dashboard_token(refreshed, latest_sha or sha)
        return {
            "authorization": refreshed["authorization"],
            "xsrf_token": refreshed["xsrf_token"],
        }


if __name__ == "__main__":
    tokens = get_dashboard_tokens()
    logger.info("Dashboard tokens listos (auth len=%s, xsrf len=%s)", len(tokens["authorization"]), len(tokens["xsrf_token"]))
