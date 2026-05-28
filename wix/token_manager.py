import os
import time
import json
import base64
import sys
import logging
import requests
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

load_dotenv()

# --------------------------
# VARIABLES DE ENTORNO
# --------------------------
CLIENT_ID = os.getenv("WIX_CLIENT_ID")
CLIENT_SECRET = os.getenv("WIX_CLIENT_SECRET")
INSTANCE_ID = os.getenv("WIX_INSTANCE_ID")
SCOPE = os.getenv("WIX_SCOPE")

GITHUB_REPO = os.getenv("GITHUB_REPO")
GITHUB_PATH_WIX = os.getenv("GITHUB_PATH_WIX", "wix_token.json")
GITHUB_PAT = os.getenv("GITHUB_PAT")

TOKEN_URL = "https://www.wixapis.com/oauth2/token"

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "wix_token_manager.log")
LOCAL_CACHE_PATH = os.path.join(BASE_DIR, "data", "wix_token.local.json")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

REQUEST_TIMEOUT = int(os.getenv("WIX_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("WIX_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("WIX_REQUEST_RETRY_SLEEP", "3"))

# Validacion de variables criticas
REQUIRED_VARS = {
    "WIX_CLIENT_ID": CLIENT_ID,
    "WIX_CLIENT_SECRET": CLIENT_SECRET,
    "WIX_INSTANCE_ID": INSTANCE_ID,
    "WIX_SCOPE": SCOPE,
    "GITHUB_REPO": GITHUB_REPO,
    "GITHUB_PAT": GITHUB_PAT,
}

missing_vars = [k for k, v in REQUIRED_VARS.items() if not v]
if missing_vars:
    logger.error("Faltan variables de entorno: %s", ", ".join(missing_vars))
    sys.exit(1)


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


def _load_local_token():
    try:
        if not os.path.exists(LOCAL_CACHE_PATH):
            return {}, None
        with open(LOCAL_CACHE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except Exception as exc:
        logger.warning("No se pudo leer cache local de Wix: %s", exc)
        return {}, None


def _save_local_token(token_data):
    try:
        os.makedirs(os.path.dirname(LOCAL_CACHE_PATH), exist_ok=True)
        with open(LOCAL_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(token_data, fh, indent=4, ensure_ascii=False)
    except Exception as exc:
        logger.warning("No se pudo guardar cache local de Wix: %s", exc)


def github_get_file(repo, path, token):
    try:
        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {"Authorization": f"token {token}"}

        r = _request("GET", url, headers=headers)
        if r is None:
            raise Exception("Sin respuesta de GitHub")

        if r.status_code == 404:
            logger.info("Archivo %s no existe en GitHub, se creara uno nuevo", path)
            return {}, None

        if r.status_code != 200:
            raise Exception(f"Error fetching file (status {r.status_code}): {r.text}")

        content = r.json()["content"]
        sha = r.json()["sha"]

        decoded = base64.b64decode(content).decode("utf-8")
        return json.loads(decoded), sha

    except requests.exceptions.RequestException as e:
        raise Exception(f"Error de conexion con GitHub: {e}")
    except json.JSONDecodeError as e:
        raise Exception(f"Error decodificando JSON desde GitHub: {e}")


def github_put_file(repo, path, token, content_dict, sha=None):
    try:
        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {"Authorization": f"token {token}"}

        encoded_content = base64.b64encode(
            json.dumps(content_dict, indent=4).encode("utf-8")
        ).decode("utf-8")

        data = {
            "message": "update wix token",
            "content": encoded_content,
        }

        if sha:
            data["sha"] = sha

        r = _request("PUT", url, headers=headers, json=data)
        if r is None:
            raise Exception("Sin respuesta de GitHub")

        if r.status_code == 409:
            logger.warning("Conflicto detectado, resolviendo merge automatico...")
            remote_content, remote_sha = github_get_file(repo, path, token)
            merged = {**remote_content, **content_dict}
            return github_put_file(repo, path, token, merged, remote_sha)

        if r.status_code not in (200, 201):
            raise Exception(f"Error uploading file (status {r.status_code}): {r.text}")

        logger.info("Archivo guardado en GitHub correctamente")
        return r.json()["content"]["sha"]

    except requests.exceptions.RequestException as e:
        raise Exception(f"Error de conexion al guardar en GitHub: {e}")


def load_token():
    try:
        token_data, sha = github_get_file(GITHUB_REPO, GITHUB_PATH_WIX, GITHUB_PAT)
        if token_data:
            _save_local_token(token_data)
        return token_data, sha
    except Exception as exc:
        logger.warning("GitHub no disponible para leer token de Wix: %s", exc)
        local_data, _ = _load_local_token()
        if local_data:
            logger.warning("Usando cache local de token de Wix.")
            return local_data, None
        raise


def save_token(token_data, sha):
    _save_local_token(token_data)
    try:
        return github_put_file(GITHUB_REPO, GITHUB_PATH_WIX, GITHUB_PAT, token_data, sha)
    except Exception as exc:
        logger.warning("No se pudo sincronizar token de Wix en GitHub: %s", exc)
        return sha


def token_expired(token_data):
    margin = 30 * 60
    return time.time() >= (token_data["expires_at"] - margin)


def request_new_token():
    data = {
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "instance_id": INSTANCE_ID,
        "scope": SCOPE,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    r = _request("POST", TOKEN_URL, headers=headers, data=data)
    if r is None:
        raise Exception("Sin respuesta del token endpoint")

    if r.status_code != 200:
        raise Exception(f"Error generating token (status {r.status_code}): {r.text}")

    token_json = r.json()
    access_token = token_json.get("access_token")
    if not access_token:
        raise Exception("No se obtuvo access_token de Wix API")

    expires_at = time.time() + 14400
    return access_token, expires_at


def get_access_token():
    token_data, sha = load_token()

    needs_refresh = (
        not token_data
        or "access_token" not in token_data
        or "expires_at" not in token_data
        or token_expired(token_data)
    )

    if needs_refresh:
        logger.info("Generando nuevo token de Wix")
        new_token, exp = request_new_token()

        token_data = {
            "access_token": new_token,
            "expires_at": exp,
            "refreshed_at": int(time.time()),
        }

        sha = save_token(token_data, sha)
        logger.info("Token actualizado (expira: %s)", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp)))
    else:
        logger.info("Token valido (expira: %s)", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(token_data["expires_at"])))

    return token_data["access_token"]


if __name__ == "__main__":
    logger.info("Wix Token Manager - Iniciando...")
    try:
        token = get_access_token()
        logger.info("Token: %s...", token[:40])
        logger.info("Proceso completado exitosamente")
    except Exception as e:
        logger.error("ERROR: %s", e)
        sys.exit(1)
