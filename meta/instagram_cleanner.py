import os
import sys
import time
import logging

import requests

# Agregar directorio raiz al path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from wix.token_manager import get_access_token
from utils.file_manager import load_json, save_json
from utils.instagram_queue import list_instagram_json_files
from utils.logging_setup import configure_logger
from pipeline.media_store import TemporaryMediaStore

BASE_PATH = os.path.join(BASE_DIR, "data")
POSTED_STATE_PATH = os.path.join(BASE_PATH, "ig_posted.json")
CLEANER_STATE_PATH = os.path.join(BASE_PATH, "instagram_cleaner_state.json")

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "instagram_cleanner.log")
logger = configure_logger(__name__, LOG_PATH)

REQUEST_TIMEOUT = int(os.getenv("WIX_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("WIX_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("WIX_REQUEST_RETRY_SLEEP", "5"))

session = requests.Session()
_auth_token = None


def _get_auth_token():
    global _auth_token
    if _auth_token is None:
        _auth_token = get_access_token()
    return _auth_token


def _request_json(method, url, headers=None, json_payload=None):
    for attempt in range(1, RETRY_COUNT + 1):
        try:
            resp = session.request(
                method,
                url,
                headers=headers,
                json=json_payload,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            logger.warning("HTTP error intento %s/%s: %s", attempt, RETRY_COUNT, exc)
            time.sleep(RETRY_SLEEP)
            continue

        if resp.status_code in (429, 500, 502, 503, 504):
            logger.warning(
                "HTTP %s intento %s/%s: %s",
                resp.status_code,
                attempt,
                RETRY_COUNT,
                resp.text[:300],
            )
            time.sleep(RETRY_SLEEP)
            continue

        try:
            return resp.status_code, resp.json()
        except ValueError:
            return resp.status_code, {"raw": resp.text}

    return None, None


def _load_state(path, key):
    data = load_json(path, default={key: {}})
    if not isinstance(data, dict):
        return {key: {}}
    if key not in data or not isinstance(data[key], dict):
        data[key] = {}
    return data


def _save_state(path, data):
    try:
        save_json(path, data)
    except Exception as exc:
        logger.warning("No se pudo guardar estado %s: %s", path, exc)


def _remove_completed_files(file_posts, posted_keys, cleaned_keys):
    removed = 0
    for archivo, posts in file_posts.items():
        if not posts:
            continue

        fully_done = True
        for post in posts:
            ig_key = post.get("ig_key")
            if not ig_key or ig_key not in posted_keys or ig_key not in cleaned_keys:
                fully_done = False
                break

        if not fully_done:
            continue

        ruta = os.path.join(BASE_PATH, archivo)
        try:
            os.remove(ruta)
            removed += 1
            logger.info("Archivo Instagram completado y eliminado: %s", archivo)
        except FileNotFoundError:
            continue
        except Exception as exc:
            logger.warning("No se pudo eliminar %s: %s", archivo, exc)

    return removed


def main():
    archivos_noticias = list_instagram_json_files(BASE_PATH)
    if not archivos_noticias:
        logger.info("No se encontraron archivos noticias_instagram_*.json")
        sys.exit(0)

    posted_state = _load_state(POSTED_STATE_PATH, "posted")
    cleaner_state = _load_state(CLEANER_STATE_PATH, "cleaned_posts")
    posted_keys = set(posted_state.get("posted", {}).keys())
    cleaned_posts = cleaner_state.setdefault("cleaned_posts", {})
    temporary_store = TemporaryMediaStore()

    file_posts = {}
    file_ids = []
    cleaned_after_delete = set()
    cleaned_without_media = set()

    for archivo in archivos_noticias:
        ruta_json = os.path.join(BASE_PATH, archivo)
        logger.info("Procesando archivo: %s", archivo)

        try:
            posts = load_json(ruta_json, default=[])
            if not isinstance(posts, list):
                logger.warning("Contenido invalido en %s, se omite.", archivo)
                continue
        except Exception as exc:
            logger.warning("Error leyendo %s: %s", archivo, exc)
            continue

        file_posts[archivo] = posts

        for post in posts:
            ig_key = post.get("ig_key")
            if not ig_key or ig_key not in posted_keys:
                continue

            if ig_key in cleaned_posts:
                continue

            temporary_store.register_metadata(
                ig_key,
                post.get("temporary_media") or [],
            )

            post_file_ids = [fid for fid in post.get("imagenes_file_id", []) if fid]
            if post_file_ids:
                file_ids.extend(post_file_ids)
                cleaned_after_delete.add(ig_key)
            elif not temporary_store.has_temporary_media(ig_key):
                cleaned_without_media.add(ig_key)

    for ig_key in cleaned_without_media:
        cleaned_posts[ig_key] = int(time.time())

    file_ids = list(dict.fromkeys(file_ids))
    logger.info("Encontrados %s file_ids unicos para borrar.", len(file_ids))

    delete_ok = True
    if file_ids:
        url = "https://www.wixapis.com/site-media/v1/bulk/files/delete"
        payload = {
            "fileIds": file_ids,
            "permanent": True,
        }

        status, body = _request_json(
            "POST",
            url,
            headers={"Authorization": f"Bearer {_get_auth_token()}", "Content-Type": "application/json"},
            json_payload=payload,
        )

        if status is None:
            logger.error("Fallo la request de borrado tras reintentos.")
            delete_ok = False
        elif status >= 300:
            logger.error("Error en borrado: %s %s", status, body)
            delete_ok = False
        else:
            logger.info("Borrado OK: %s %s", status, body)

    if delete_ok:
        timestamp = int(time.time())
        for ig_key in cleaned_after_delete:
            cleaned_posts[ig_key] = timestamp

    temporary_cleanup = temporary_store.cleanup_confirmed(posted_keys)
    if temporary_cleanup["failed"]:
        logger.warning(
            "Limpieza temporal R2/WordPress/Wix pendiente: deleted=%s failed=%s",
            temporary_cleanup["deleted"],
            temporary_cleanup["failed"],
        )
    else:
        logger.info(
            "Limpieza temporal ledger completada: deleted=%s",
            temporary_cleanup["deleted"],
        )

    for ig_key in posted_keys:
        if temporary_store.is_cleanup_complete(ig_key):
            cleaned_posts[ig_key] = int(time.time())

    _save_state(CLEANER_STATE_PATH, cleaner_state)

    removed = _remove_completed_files(file_posts, posted_keys, set(cleaned_posts.keys()))
    if removed:
        logger.info("Archivos Instagram eliminados tras limpieza: %s", removed)


if __name__ == "__main__":
    main()
