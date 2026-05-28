import os
import json
import base64
import mimetypes
import time
import sys
import logging
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

GENERATE_URL = "https://www.wixapis.com/site-media/v1/files/generate-upload-url"
FILE_INFO_URL = "https://www.wixapis.com/site-media/v1/files"

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "upload_image_wix.log")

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


def upload_image_wix(file_path, file_name, auth_token):
    if not auth_token:
        logger.error("AUTH_TOKEN vacio")
        return None, None, None

    if not os.path.exists(file_path):
        logger.error("No existe el archivo: %s", file_path)
        return None, None, None

    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type:
        mime_type = "application/octet-stream"

    res = _request(
        "POST",
        GENERATE_URL,
        headers={"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"},
        json={"mimeType": mime_type, "fileName": file_name, "private": False},
    )

    if not res or res.status_code != 200:
        logger.error("Error al solicitar URL de carga: %s", res.text if res else "sin respuesta")
        return None, None, None

    data = res.json()
    upload_url = data.get("uploadUrl")
    if not upload_url:
        logger.error("No se encontro uploadUrl en la respuesta")
        return None, None, None

    with open(file_path, "rb") as f:
        put_res = _request("PUT", upload_url, data=f, headers={"Content-Type": mime_type})

    if not put_res or put_res.status_code not in (200, 201):
        logger.error("Error al subir archivo: %s", put_res.text if put_res else "sin respuesta")
        return None, None, None

    try:
        token = upload_url.split("/")[-1]
        payload_part = token.split(".")[1]
        payload_part += "=" * (-len(payload_part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_part.encode()))
        path = payload.get("path")
        if not path:
            logger.error("No se encontro path en el token")
            return None, None, None
        file_id = path.split("/")[-1]
    except Exception as exc:
        logger.error("Error al extraer fileId del token: %s", exc)
        return None, None, None

    info_res = _request(
        "GET",
        f"{FILE_INFO_URL}/{file_id}",
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    if not info_res or info_res.status_code != 200:
        logger.error("Error al obtener info del archivo: %s", info_res.text if info_res else "sin respuesta")
        return None, None, None

    file_info = info_res.json()
    public_url = file_info.get("file", {}).get("url")
    display_name = file_info.get("file", {}).get("displayName")
    file_id_real = file_info.get("file", {}).get("id")

    if not public_url or not file_id_real:
        logger.error("No se encontro URL publica o file_id")
        return None, None, None

    logger.info("Upload OK: %s", public_url)
    return display_name, file_id_real, public_url
