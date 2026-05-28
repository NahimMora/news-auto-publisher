import os
import time
import logging
import sys
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from token_manager import get_access_token
from utils.logging_setup import configure_logger

AUTH_TOKEN = get_access_token()
MIME_TYPE = "image/jpeg"

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "upload_image_wix_simple.log")

logger = configure_logger(__name__, LOG_PATH)

REQUEST_TIMEOUT = int(os.getenv("WIX_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("WIX_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("WIX_REQUEST_RETRY_SLEEP", "3"))

SESSION = requests.Session()


def _request(method, url, **kwargs):
    for attempt in range(1, RETRY_COUNT + 1):
        try:
            resp = SESSION.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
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


def generate_upload_url(file_name):
    url = "https://www.wixapis.com/site-media/v1/files/generate-upload-url"
    headers = {"Authorization": AUTH_TOKEN, "Content-Type": "application/json"}
    data = {"mimeType": MIME_TYPE, "fileName": file_name}

    response = _request("POST", url, headers=headers, json=data)
    if not response or response.status_code != 200:
        raise Exception(f"Error generando upload URL: {response.text if response else 'sin respuesta'}")

    return response.json()["uploadUrl"]


def upload_image_wix(file_path, file_name):
    upload_url = generate_upload_url(file_name)

    with open(file_path, "rb") as f:
        headers = {"Content-Type": MIME_TYPE}
        r = _request("PUT", upload_url, headers=headers, data=f)

    if not r or r.status_code not in (200, 201):
        raise Exception(f"Error subiendo imagen: {r.text if r else 'sin respuesta'}")

    return get_public_url(file_name)


def get_public_url(file_name):
    url = "https://www.wixapis.com/site-media/v1/files"
    headers = {"Authorization": AUTH_TOKEN}
    resp = _request("GET", url, headers=headers)
    if not resp or resp.status_code != 200:
        raise Exception(f"Error obteniendo archivos de Wix: {resp.text if resp else 'sin respuesta'}")

    files = resp.json().get("items", [])
    for f in files:
        if f.get("name") == file_name:
            return f.get("fileUrl")

    raise Exception(f"No se encontro la URL publica para el archivo: {file_name}")
