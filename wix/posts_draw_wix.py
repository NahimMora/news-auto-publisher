import os
import time
import sys
import logging
import hashlib
import requests
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

try:
    import openai
except Exception:
    openai = None

from json_wix import preparar_estructura_wix
from token_manager import get_access_token

if load_dotenv is not None:
    load_dotenv()

AUTH_TOKEN = get_access_token()
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
DATA_PATH = os.path.join(BASE_DIR, "data")
INSTAGRAM_QUEUE_PATH = os.path.join(DATA_PATH, "noticias_instagram_queue.json")
SOCIAL_QUEUE_PATH = os.path.join(DATA_PATH, "noticias_sociales_pendientes.json")
PIPELINE_RESUME_PATH = os.path.join(DATA_PATH, "pipeline_resume_state.json")

from utils.file_manager import load_json, save_json
from utils.instagram_queue import load_instagram_queue, save_instagram_queue
from utils.pipeline_resume import get_stage_entry, mark_stage_done
from utils.social_queue import (
    bootstrap_social_queue,
    is_valid_social_post,
    load_social_queue,
    save_social_queue,
)
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "posts_draw_wix.log")

logger = configure_logger(__name__, LOG_PATH)

REQUEST_TIMEOUT = int(os.getenv("WIX_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("WIX_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("WIX_REQUEST_RETRY_SLEEP", "3"))

SESSION = requests.Session()

URL_DRAFT = "https://www.wixapis.com/blog/v3/draft-posts/"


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


def eliminar_ultimo_archivo(prefijo):
    archivos = [f for f in os.listdir(DATA_PATH) if f.startswith(prefijo) and f.endswith(".json")]
    if not archivos:
        logger.info("No se encontro ningun archivo con prefijo %s", prefijo)
        return
    archivos_rutas = [os.path.join(DATA_PATH, f) for f in archivos]
    archivo_reciente = max(archivos_rutas, key=os.path.getmtime)
    try:
        os.remove(archivo_reciente)
        logger.info("Eliminado: %s", archivo_reciente)
    except Exception as e:
        logger.warning("No se pudo eliminar %s: %s", archivo_reciente, e)


def eliminar_archivo(path):
    try:
        os.remove(path)
        logger.info("Eliminado: %s", path)
    except FileNotFoundError:
        return
    except Exception as exc:
        logger.warning("No se pudo eliminar %s: %s", path, exc)


def _build_pin_client():
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from pipeline.wix.wix_pin_client import WixPinClient
        return WixPinClient()
    except Exception as exc:
        logger.warning("No se pudo inicializar WixPinClient: %s", exc)
        return None


def publicar_draft(draft_id, pin_client=None):
    url = f"https://www.wixapis.com/blog/v3/draft-posts/{draft_id}/publish"
    headers = {"Content-Type": "application/json", "Authorization": AUTH_TOKEN}

    response = _request("POST", url, headers=headers, json={})
    if not response or response.status_code != 200:
        logger.warning("Error al publicar draft %s: %s", draft_id, response.text if response else "sin respuesta")
        return None

    data = response.json()
    post_id = data.get("postId")
    if not post_id:
        logger.warning("No se pudo obtener post_id despues de publicar")
        return None

    if pin_client:
        logger.info("Pinning Wix post: %s", post_id)
        try:
            pin_client.pin_post(post_id)
            logger.info("Wix post pinned successfully")
        except Exception as exc:
            logger.warning("Wix pin failed: %s", exc)

    url_get = f"https://www.wixapis.com/v3/posts/{post_id}?fieldsets=URL"
    response_get = _request("GET", url_get, headers=headers)
    if not response_get or response_get.status_code != 200:
        logger.warning("Error obteniendo URL del post %s: %s", post_id, response_get.text if response_get else "sin respuesta")
        return None

    post_data = response_get.json().get("post", {})
    url_obj = post_data.get("url", {})
    base = url_obj.get("base", "")
    path = url_obj.get("path", "")
    url_final = f"{base}{path}" if base and path else None

    logger.info("Post publicado: %s", url_final)
    return url_final


def cargar_o_crear_json(path):
    data = load_json(path, default=[])
    return data if isinstance(data, list) else []

def _normalizar_texto(texto):
    return normalize_text_for_key(texto)


def _is_placeholder_title(value):
    return _normalizar_texto(value) in {"sin titulo", "sin título"}


def _make_key(publicacion):
    link = publicacion.get("source_url") or publicacion.get("link") or publicacion.get("url")
    if link:
        base = canonicalize_url_for_key(link)
        return "link:" + hashlib.sha1(base.encode("utf-8")).hexdigest()
    content = publicacion.get("content") or publicacion.get("post") or publicacion.get("mensaje") or ""
    base = _normalizar_texto(content)
    return "content:" + hashlib.sha1(base.encode("utf-8")).hexdigest()

def deduplicar_publicaciones(publicaciones):
    vistas = set()
    resultado = []
    for pub in publicaciones:
        if not is_valid_social_post(pub):
            continue
        key = _make_key(pub)
        if key in vistas:
            continue
        vistas.add(key)
        resultado.append(pub)
    return resultado


def _build_publication_keys(publicaciones):
    keys = set()
    for pub in publicaciones or []:
        if not isinstance(pub, dict):
            continue
        key = _make_key(pub)
        if key:
            keys.add(key)
    return keys


def _sync_social_history_item(path, history_items, publication):
    updated = deduplicar_publicaciones((history_items or []) + [publication])
    save_json(path, updated)
    return updated


def _sync_social_queue_item(path, queue_items, publication):
    updated = list(queue_items or [])
    updated.append(publication)
    save_social_queue(path, updated)
    return load_social_queue(path)


def _sync_instagram_queue_item(path, queue_items, instagram_item):
    updated = list(queue_items or [])
    updated.append(instagram_item)
    save_instagram_queue(path, updated)
    return load_instagram_queue(path)


def main():
    publish_limit = max(0, int(os.getenv("WEB_PUBLISH_LIMIT", "0") or 0))
    keep_input = os.getenv("WEB_PUBLISH_KEEP_INPUT", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    processed_total = 0
    limit_reached = False

    if not os.path.exists(DATA_PATH):
        logger.error("No existe el directorio data: %s", DATA_PATH)
        return

    try:
        todos_archivos = os.listdir(DATA_PATH)
        archivos_noticias = [
            f for f in todos_archivos
            if f.startswith("nuevas_noticias_") and f.endswith(".json")
        ]
    except Exception as e:
        logger.error("Error al leer el directorio %s: %s", DATA_PATH, e)
        return

    if not archivos_noticias:
        logger.info("No se encontraron archivos de noticias.")
        return

    logger.info("Se encontraron %s archivos de noticias", len(archivos_noticias))

    openai_client = None
    gemini_api_key = os.getenv("GEMINI_API_KEY")
    if openai and gemini_api_key:
        try:
            openai.api_key = gemini_api_key
            openai.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
            openai_client = openai
        except Exception as exc:
            logger.warning("No se pudo inicializar cliente Gemini para categorias: %s", exc)
            openai_client = None
    elif not openai:
        logger.warning("Libreria openai no disponible. Se usaran heuristicas y fallback Salta.")
    else:
        logger.warning("GEMINI_API_KEY no configurada. Se usaran heuristicas y fallback Salta.")

    pin_client = _build_pin_client()

    publicaciones = []
    ruta_acumulado = os.path.join(DATA_PATH, "noticias_facebook.json")
    noticias_previas = cargar_o_crear_json(ruta_acumulado)
    historial_social_keys = _build_publication_keys(noticias_previas)
    social_queue = bootstrap_social_queue(SOCIAL_QUEUE_PATH, ruta_acumulado)
    instagram_queue = load_instagram_queue(INSTAGRAM_QUEUE_PATH)
    for archivo in archivos_noticias:
        logger.info("Procesando archivo: %s", archivo)
        ruta_completa = os.path.join(DATA_PATH, archivo)
        draft_posts = preparar_estructura_wix(ruta_completa, AUTH_TOKEN, openai_client=openai_client)
        logger.info("Posts preparados desde %s: %s", archivo, len(draft_posts))
        if not draft_posts:
            eliminar_archivo(ruta_completa)
            continue

        headers = {"Content-Type": "application/json", "Authorization": AUTH_TOKEN}
        exitos_archivo = 0

        for post in draft_posts:
            if publish_limit and processed_total >= publish_limit:
                limit_reached = True
                break
            processed_total += 1

            payload = post.get("payload", {})
            titulo = post.get("source_title") or payload.get("draftPost", {}).get("title", "Sin titulo")
            if _is_placeholder_title(titulo):
                logger.warning("Noticia omitida antes de Wix por titulo placeholder: %r", titulo)
                exitos_archivo += 1
                continue
            noticia_original = dict(post.get("source_news") or {})
            raw_source_url = (
                post.get("source_url", "")
                or noticia_original.get("source_url")
                or noticia_original.get("canonical_url")
                or noticia_original.get("url")
                or noticia_original.get("link")
                or ""
            )
            noticia_original["source_url"] = (
                canonicalize_url_for_key(raw_source_url) or str(raw_source_url).strip()
            )
            resume_item = {
                "source_url": noticia_original["source_url"],
                "source_title": titulo,
            }
            source_history_key = (
                _make_key({"source_url": noticia_original["source_url"]})
                if noticia_original["source_url"]
                else None
            )
            if source_history_key and source_history_key in historial_social_keys:
                logger.info(
                    "Noticia ya sincronizada previamente, se omite para no republicar: %s",
                    noticia_original["source_url"],
                )
                exitos_archivo += 1
                continue

            wix_stage = get_stage_entry(PIPELINE_RESUME_PATH, resume_item, "wix_published")
            draft_stage = get_stage_entry(PIPELINE_RESUME_PATH, resume_item, "wix_draft_created")
            url_publicada = wix_stage.get("wix_post_url") if wix_stage else None
            draft_id = draft_stage.get("draft_id") if draft_stage else None

            if url_publicada:
                logger.info("Post Wix ya publicado segun checkpoint, se reutiliza URL: %s", url_publicada)
            else:
                if draft_id:
                    logger.info("Se retoma draft previo %s para %s", draft_id, titulo)
                    url_publicada = publicar_draft(draft_id, pin_client=pin_client)

                if not url_publicada:
                    response = _request("POST", URL_DRAFT, headers=headers, json=payload)
                    if not response or response.status_code != 200:
                        logger.warning("Error creando draft: %s", response.text if response else "sin respuesta")
                        continue

                    draft_id = response.json()["draftPost"]["id"]
                    logger.info("Draft creado: %s", draft_id)
                    mark_stage_done(
                        PIPELINE_RESUME_PATH,
                        resume_item,
                        "wix_draft_created",
                        {"draft_id": draft_id},
                    )

                    url_publicada = publicar_draft(draft_id, pin_client=pin_client)

                if not url_publicada:
                    continue

                mark_stage_done(
                    PIPELINE_RESUME_PATH,
                    resume_item,
                    "wix_published",
                    {"draft_id": draft_id, "wix_post_url": url_publicada},
                )

            publicacion = {
                "content": f"{titulo}\n\nNoticia: {url_publicada}",
                "link": url_publicada,
                "source_url": noticia_original["source_url"],
                "source_title": titulo,
            }
            if not is_valid_social_post(publicacion):
                logger.warning(
                    "Publicacion social omitida por datos invalidos: titulo=%r source_url=%r link=%r",
                    titulo,
                    noticia_original["source_url"],
                    url_publicada,
                )
                exitos_archivo += 1
                continue
            noticia_original["source_title"] = titulo
            noticia_original["wix_post_url"] = url_publicada

            noticias_previas = _sync_social_history_item(ruta_acumulado, noticias_previas, publicacion)
            mark_stage_done(
                PIPELINE_RESUME_PATH,
                resume_item,
                "social_history_synced",
                {"wix_post_url": url_publicada},
            )

            social_queue = _sync_social_queue_item(SOCIAL_QUEUE_PATH, social_queue, publicacion)
            mark_stage_done(
                PIPELINE_RESUME_PATH,
                resume_item,
                "social_queued",
                {"wix_post_url": url_publicada},
            )

            instagram_queue = _sync_instagram_queue_item(INSTAGRAM_QUEUE_PATH, instagram_queue, noticia_original)
            mark_stage_done(
                PIPELINE_RESUME_PATH,
                resume_item,
                "instagram_queued",
                {"wix_post_url": url_publicada},
            )

            publicaciones.append(publicacion)
            historial_social_keys.add(_make_key(publicacion))
            exitos_archivo += 1

        if exitos_archivo == len(draft_posts) and not keep_input and not limit_reached:
            eliminar_archivo(ruta_completa)
        else:
            logger.warning(
                "Se conserva %s porque no todas las publicaciones salieron bien (%s/%s).",
                ruta_completa,
                exitos_archivo,
                len(draft_posts),
            )
        if limit_reached:
            logger.info("Limite web alcanzado: %s", publish_limit)
            break

    publicaciones = deduplicar_publicaciones(publicaciones)
    noticias_previas = deduplicar_publicaciones(noticias_previas)
    save_json(ruta_acumulado, noticias_previas)
    save_social_queue(SOCIAL_QUEUE_PATH, social_queue)
    save_instagram_queue(INSTAGRAM_QUEUE_PATH, instagram_queue)

    logger.info(
        "JSON actualizado: %s | Agregadas: %s | Historial total: %s | Cola social pendiente: %s",
        ruta_acumulado,
        len(publicaciones),
        len(noticias_previas),
        len(load_social_queue(SOCIAL_QUEUE_PATH)),
    )


if __name__ == "__main__":
    main()
