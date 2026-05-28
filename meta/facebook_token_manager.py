import os
import time
import json
import base64
import requests
import sys
from dotenv import load_dotenv

load_dotenv()

# --------------------------
# VARIABLES DE ENTORNO
# --------------------------
APP_ID = os.getenv("FB_APP_ID")
APP_SECRET = os.getenv("FB_APP_SECRET")
LONG_LIVED_USER_TOKEN = os.getenv("FB_LONG_LIVED_USER_TOKEN")
PAGES = os.getenv("FB_PAGES", "").split(",")

GITHUB_REPO = os.getenv("GITHUB_REPO")       # ej: "usuario/repo"
GITHUB_PATH = os.getenv("GITHUB_PATH")       # ej: "fb_tokens.json"
GITHUB_PAT = os.getenv("GITHUB_PAT")
GITHUB_SYNC_ENABLED = bool(GITHUB_REPO and GITHUB_PATH and GITHUB_PAT)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_CACHE_PATH = os.path.join(BASE_DIR, "data", "fb_tokens.local.json")


def _validate_runtime_env(require_pages=False):
    required = {
        "FB_APP_ID": APP_ID,
        "FB_APP_SECRET": APP_SECRET,
        "FB_LONG_LIVED_USER_TOKEN": LONG_LIVED_USER_TOKEN,
    }
    if require_pages:
        required["FB_PAGES"] = PAGES

    missing_vars = [k for k, v in required.items() if not v or v == [""]]
    if missing_vars:
        raise RuntimeError(f"Faltan variables de entorno: {', '.join(missing_vars)}")


def _load_local_tokens():
    try:
        if not os.path.exists(LOCAL_CACHE_PATH):
            return {}, None
        with open(LOCAL_CACHE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except Exception as exc:
        print(f"[WARNING] No se pudo leer cache local de Facebook: {exc}")
        return {}, None


def _save_local_tokens(tokens):
    try:
        os.makedirs(os.path.dirname(LOCAL_CACHE_PATH), exist_ok=True)
        with open(LOCAL_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(tokens, fh, indent=4, ensure_ascii=False)
    except Exception as exc:
        print(f"[WARNING] No se pudo guardar cache local de Facebook: {exc}")


# --------------------------
# FUNCIONES DE GITHUB
# --------------------------

def github_get_file(repo, path, token):
    """
    Descarga un archivo desde GitHub usando la API y devuelve:
    - contenido JSON (dict)
    - sha actual
    """
    try:
        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {"Authorization": f"token {token}"}

        r = requests.get(url, headers=headers, timeout=10)

        if r.status_code == 404:
            print(f"[INFO] Archivo {path} no existe en GitHub, se creara uno nuevo")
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
    """
    Sube archivo a GitHub con control de version.
    Maneja automaticamente conflictos (409).
    """
    try:
        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {"Authorization": f"token {token}"}

        encoded_content = base64.b64encode(
            json.dumps(content_dict, indent=4).encode("utf-8")
        ).decode("utf-8")

        data = {
            "message": "update fb tokens",
            "content": encoded_content,
        }

        if sha:
            data["sha"] = sha

        r = requests.put(url, headers=headers, json=data, timeout=10)

        if r.status_code == 409:
            print("[WARNING] Conflicto detectado, resolviendo merge automatico...")
            remote_content, remote_sha = github_get_file(repo, path, token)
            merged = {**remote_content, **content_dict}
            return github_put_file(repo, path, token, merged, remote_sha)

        if r.status_code not in (200, 201):
            raise Exception(f"Error uploading file (status {r.status_code}): {r.text}")

        print("[SUCCESS] Archivo guardado en GitHub correctamente")
        return r.json()["content"]["sha"]

    except requests.exceptions.RequestException as e:
        raise Exception(f"Error de conexion al guardar en GitHub: {e}")


# --------------------------
# TOKEN UTILS
# --------------------------

def debug_user_token_expires():
    """
    Usa /debug_token para obtener la fecha real de expiracion del long-lived user token.
    Retorna timestamp en segundos.
    """
    try:
        url = "https://graph.facebook.com/debug_token"
        params = {
            "input_token": LONG_LIVED_USER_TOKEN,
            "access_token": f"{APP_ID}|{APP_SECRET}",
        }
        r = requests.get(url, params=params, timeout=10)

        if r.status_code != 200:
            raise Exception(f"debug_token error (status {r.status_code}): {r.text}")

        data = r.json().get("data", {})
        expires_at = data.get("expires_at", 0)

        if expires_at == 0:
            print("[WARNING] Token de usuario no tiene fecha de expiracion o es permanente")
            return int(time.time() + (60 * 24 * 60 * 60))

        return expires_at

    except requests.exceptions.RequestException as e:
        raise Exception(f"Error verificando token de usuario: {e}")


def load_tokens():
    """
    Lee tokens desde GitHub y cae a cache local si GitHub no responde.
    """
    _validate_runtime_env()

    if GITHUB_SYNC_ENABLED:
        try:
            tokens, sha = github_get_file(GITHUB_REPO, GITHUB_PATH, GITHUB_PAT)
            if tokens:
                _save_local_tokens(tokens)
            return tokens, sha
        except Exception as exc:
            print(f"[WARNING] GitHub no disponible para leer tokens de Facebook: {exc}")

    local_tokens, _ = _load_local_tokens()
    if local_tokens:
        print("[WARNING] Usando cache local de tokens de Facebook.")
        return local_tokens, None

    print("[WARNING] No hay tokens en GitHub/cache local. Se intentara regenerar desde Meta.")
    return {}, None


def save_tokens(tokens, sha):
    """
    Guarda tokens localmente y sincroniza GitHub si esta habilitado.
    """
    _save_local_tokens(tokens)

    if not GITHUB_SYNC_ENABLED:
        print("[WARNING] Sync a GitHub deshabilitado para tokens de Facebook.")
        return sha

    try:
        return github_put_file(GITHUB_REPO, GITHUB_PATH, GITHUB_PAT, tokens, sha)
    except Exception as exc:
        print(f"[WARNING] No se pudo sincronizar tokens de Facebook en GitHub: {exc}")
        return sha


def token_expired(page_data):
    """
    Verifica si un token ya expiro (con margen de 24h).
    """
    margin = 24 * 60 * 60
    return time.time() >= (page_data["expires_at"] - margin)


def request_new_page_token(page_id, user_token_exp):
    """
    Genera un nuevo token de pagina basado en el long-lived user token.
    """
    try:
        url = f"https://graph.facebook.com/v18.0/{page_id}"
        params = {
            "fields": "access_token",
            "access_token": LONG_LIVED_USER_TOKEN,
        }

        r = requests.get(url, params=params, timeout=10)

        if r.status_code != 200:
            raise Exception(f"Error requesting page token (status {r.status_code}): {r.text}")

        page_token = r.json().get("access_token")

        if not page_token:
            raise Exception(f"No se obtuvo access_token para pagina {page_id}")

        return page_token, user_token_exp

    except requests.exceptions.RequestException as e:
        raise Exception(f"Error de conexion al obtener token de pagina: {e}")


def get_page_token(page_id):
    """
    Obtiene el token de una pagina, regenerandolo si es necesario.
    """
    _validate_runtime_env()
    if not page_id:
        raise RuntimeError("Se intento obtener token de Facebook con page_id vacio")

    tokens, sha = load_tokens()
    page_data = tokens.get(page_id) if isinstance(tokens.get(page_id), dict) else None

    needs_refresh = (
        not page_data
        or "access_token" not in page_data
        or "expires_at" not in page_data
        or token_expired(page_data)
    )

    if needs_refresh:
        print(f"[INFO] Generando nuevo token para pagina {page_id}")
        user_token_expires = debug_user_token_expires()
        new_token, exp = request_new_page_token(page_id, user_token_expires)

        tokens[page_id] = {
            "access_token": new_token,
            "expires_at": exp,
            "refreshed_at": int(time.time()),
        }

        sha = save_tokens(tokens, sha)
        print(f"[SUCCESS] Token actualizado (expira: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(exp))})")
    else:
        print(f"[INFO] Token valido para {page_id} (expira: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(tokens[page_id]['expires_at']))})")

    return tokens[page_id]["access_token"]


# --------------------------
# EJEMPLO DE USO
# --------------------------
if __name__ == "__main__":
    print("=" * 60)
    print("Facebook Token Manager - Iniciando...")
    print("=" * 60)

    try:
        _validate_runtime_env(require_pages=True)
        for page in PAGES:
            page = page.strip()
            if not page:
                continue

            print(f"\nProcesando pagina: {page}")
            token = get_page_token(page)
            print(f"Token: {token[:40]}...")

        print("\n" + "=" * 60)
        print("Proceso completado exitosamente")
        print("=" * 60)

    except Exception as e:
        print("\n" + "=" * 60)
        print(f"ERROR: {e}")
        print("=" * 60)
        sys.exit(1)
