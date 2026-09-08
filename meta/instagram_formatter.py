import os
import json
import sys
import time
import logging
import hashlib
from datetime import datetime

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from pipeline.media_store import TemporaryMediaStore
from utils.image_processor import (
    normalize_for_instagram_blur,
    normalize_for_instagram_pink_card,
    normalize_for_instagram_carousel_secondary,
    process_image,
)
from utils.instagram_queue import load_instagram_queue, save_instagram_queue
from utils.file_manager import load_json, save_json
from utils.news_filters import (
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    register_filtered_news,
)
from utils.logging_setup import configure_logger
from utils.url_normalization import canonicalize_url_for_key

# --- CONFIG ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_PATH = os.path.join(BASE_DIR, "data")
LIMITE = 2000
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "instagram_formatter.log")

logger = configure_logger(__name__, LOG_PATH)

UPLOAD_RETRY_COUNT = int(os.getenv("IG_TEMP_UPLOAD_RETRY_COUNT", os.getenv("WIX_UPLOAD_RETRY_COUNT", "3")))
UPLOAD_RETRY_SLEEP = int(os.getenv("IG_TEMP_UPLOAD_RETRY_SLEEP", os.getenv("WIX_UPLOAD_RETRY_SLEEP", "3")))
STATE_PATH = os.path.join(BASE_PATH, "instagram_formatter_state.json")
QUEUE_PATH = os.path.join(BASE_PATH, "noticias_instagram_queue.json")
REPROCESS_ALL = os.getenv("IG_FORMATTER_REPROCESS_ALL", "0") == "1"
IG_NORMALIZE_IMAGES = os.getenv("IG_NORMALIZE_IMAGES", "1") != "0"
IG_WATERMARK_PATH = os.getenv(
    "IG_WATERMARK_PATH",
    os.path.join(BASE_DIR, 'data', 'logo_HolaSalta.png'),
)
IG_SQUARE_LOGO_PATH = os.getenv(
    "IG_SQUARE_LOGO_PATH",
    os.path.join(BASE_DIR, 'data', 'logo_cuadrado.png'),
)
IG_FOOTER_LOGO_PATH = os.getenv(
    "IG_FOOTER_LOGO_PATH",
    os.path.join(BASE_DIR, 'data', 'www.HolaSalta.com.png'),
)
IG_SLIDE_ICON_PATH = os.getenv(
    "IG_SLIDE_ICON_PATH",
    os.path.join(BASE_DIR, 'data', 'icono_deslizar.png'),
)
IG_WATERMARK_OPACITY = float(os.getenv("IG_WATERMARK_OPACITY", "1.0"))
IG_WATERMARK_SCALE = float(os.getenv("IG_WATERMARK_SCALE", "0.4"))
IG_WATERMARK_POSITION = os.getenv("IG_WATERMARK_POSITION", "center")
IG_WATERMARK_MARGIN = int(os.getenv("IG_WATERMARK_MARGIN", "0"))
IG_TARGET_SIZE = tuple(map(int, os.getenv("IG_TARGET_SIZE", "1080,1350").split(",")))
IG_TITLE_FONT_PATH = os.getenv(
    "IG_TITLE_FONT_PATH",
    os.path.join(BASE_DIR, 'data', 'Anton-Regular.ttf'),
)
IG_TITLE_COLOR = tuple(map(int, os.getenv("IG_TITLE_COLOR", "255,255,255").split(",")))
IG_TITLE_STROKE_COLOR = tuple(map(int, os.getenv("IG_TITLE_STROKE_COLOR", "231,84,128").split(",")))
IG_TITLE_STROKE_WIDTH = int(os.getenv("IG_TITLE_STROKE_WIDTH", "4"))
IG_TITLE_SHADOW_COLOR = tuple(map(int, os.getenv("IG_TITLE_SHADOW_COLOR", "0,0,0").split(",")))
IG_TITLE_SHADOW_OFFSET = tuple(map(int, os.getenv("IG_TITLE_SHADOW_OFFSET", "3,3").split(",")))
IG_THEME_GRAY_TOP = tuple(map(int, os.getenv("IG_THEME_GRAY_TOP", "35,35,35").split(",")))
IG_THEME_GRAY_BOTTOM = tuple(map(int, os.getenv("IG_THEME_GRAY_BOTTOM", "90,90,90").split(",")))


def _load_state():
    data = load_json(STATE_PATH, default={"processed_files": []})
    if not isinstance(data, dict):
        return {"processed_files": []}
    processed_files = data.get("processed_files")
    data["processed_files"] = processed_files if isinstance(processed_files, list) else []
    return data


def _save_state(state):
    try:
        save_json(STATE_PATH, state)
    except Exception as exc:
        logger.warning("No se pudo guardar estado: %s", exc)


def eliminar_ultimo_archivo(prefijo):
    archivos = [f for f in os.listdir(BASE_PATH) if f.startswith(prefijo) and f.endswith(".json")]
    if not archivos:
        logger.info("No se encontro ningun archivo con prefijo %s", prefijo)
        return
    archivos_rutas = [os.path.join(BASE_PATH, f) for f in archivos]
    archivo_reciente = max(archivos_rutas, key=os.path.getmtime)
    try:
        os.remove(archivo_reciente)
        logger.info("Eliminado: %s", archivo_reciente)
    except Exception as e:
        logger.warning("No se pudo eliminar %s: %s", archivo_reciente, e)


def _upload_with_retry(img_path, nombre, ig_key, media_store):
    for attempt in range(1, UPLOAD_RETRY_COUNT + 1):
        try:
            return media_store.upload(
                img_path,
                file_name=nombre,
                ig_key=ig_key,
            )
        except Exception as exc:
            logger.warning("Upload fallido %s/%s: %s", attempt, UPLOAD_RETRY_COUNT, exc)
            if _is_temp_media_rate_limited(exc):
                raise
            time.sleep(UPLOAD_RETRY_SLEEP)
    return None


def _is_temp_media_rate_limited(exc):
    return "temporary_media_rate_limited" in str(exc).lower()


def _dedupe_instagram_posts(posts):
    seen = set()
    result = []

    for post in posts:
        if not isinstance(post, dict):
            continue
        ig_key = post.get("ig_key")
        if not ig_key or ig_key in seen:
            continue
        seen.add(ig_key)
        result.append(post)

    return result


def _build_instagram_post(noticia, media_store):
    titulo = noticia.get("titulo") or noticia.get("source_title") or ""
    titulo = titulo.strip()
    wordpress_post_url = (
        noticia.get("wordpress_post_url")
        or noticia.get("link")
        or ""
    ).strip()
    full_story_text = (
        f"Noticia completa: {wordpress_post_url}"
        if wordpress_post_url
        else "Noticia completa en www.HolaSalta.com"
    )

    parrafos = []
    for p in noticia.get("parrafos", []):
        if isinstance(p, str):
            texto = p.strip()
            if texto:
                parrafos.append(texto)
        elif isinstance(p, dict) and "items" in p:
            for item in p["items"]:
                if isinstance(item, str) and item.strip():
                    parrafos.append(item.strip())
        else:
            logger.info("Parrafo ignorado (no-string): %s", p)

    bloques = []
    if titulo:
        bloques.append(titulo)
    bloques.extend(parrafos)

    texto_completo = ""
    for bloque in bloques:
        candidato = bloque if texto_completo == "" else texto_completo + "\n\n" + bloque
        if len(candidato) > LIMITE:
            if texto_completo == "":
                available = max(0, LIMITE - len(full_story_text) - 2)
                texto_truncado = bloque[:available].rstrip()
                texto_completo = texto_truncado + "\n\n" + full_story_text
            else:
                available = max(0, LIMITE - len(full_story_text) - 2)
                texto_completo = texto_completo[:available].rstrip() + "\n\n" + full_story_text
            break
        texto_completo = candidato

    if texto_completo == "":
        texto_completo = full_story_text
    elif wordpress_post_url and full_story_text not in texto_completo:
        available = max(0, LIMITE - len(full_story_text) - 2)
        texto_completo = texto_completo[:available].rstrip() + "\n\n" + full_story_text

    imagenes_locales = []
    had_media_candidates = bool(
        noticia.get("imagen_optimizada")
        or noticia.get("imagen")
        or noticia.get("imagenes_secundarias")
        or noticia.get("imagenes_url")
    )
    if noticia.get("imagen_optimizada"):
        imagenes_locales.append(noticia["imagen_optimizada"])
    elif noticia.get("imagen"):
        imagenes_locales.append(noticia["imagen"])

    for img_sec in noticia.get("imagenes_secundarias", []):
        imagenes_locales.append(img_sec)

    temp_dir = None
    if not imagenes_locales and noticia.get("imagenes_url"):
        temp_dir = os.path.join(BASE_PATH, "ig_tmp")
        os.makedirs(temp_dir, exist_ok=True)
        urls = noticia.get("imagenes_url", [])
        if isinstance(urls, str):
            urls = [urls]
        for idx, url in enumerate(urls):
            if not url:
                continue
            temp_name = f"{titulo.replace(' ', '_')}_{idx}_src.jpg"
            local_path = process_image(url, temp_name, temp_dir)
            if local_path:
                imagenes_locales.append(local_path)

    source_link = noticia.get("source_url") or noticia.get("url") or noticia.get("link", "")
    key_seed = canonicalize_url_for_key(source_link) or f"{source_link}|{titulo}"
    ig_key = hashlib.sha1(key_seed.encode("utf-8")).hexdigest()

    imagenes_subidas = []
    imagenes_file_id = []
    temporary_media = []
    has_multiple = len(imagenes_locales) > 1

    for idx, img_path in enumerate(imagenes_locales):
        nombre = f"{titulo.replace(' ', '_')}_{idx}.jpg"
        path_to_upload = img_path
        temp_path = None

        if IG_NORMALIZE_IMAGES:
            if idx == 0:
                temp_path = normalize_for_instagram_pink_card(
                    img_path,
                    output_filename=f"{titulo.replace(' ', '_')}_{idx}_ig.jpg",
                    folder=os.path.dirname(img_path),
                    target_size=IG_TARGET_SIZE,
                    corner_logo_path=IG_SQUARE_LOGO_PATH,
                    slide_icon_path=IG_SLIDE_ICON_PATH if has_multiple else None,
                    center_logo_path=IG_WATERMARK_PATH,
                    footer_logo_path=IG_FOOTER_LOGO_PATH,
                    title_text=titulo,
                    title_font_path=IG_TITLE_FONT_PATH,
                    title_color=IG_TITLE_COLOR,
                    title_shadow_color=IG_TITLE_SHADOW_COLOR,
                    title_shadow_offset=IG_TITLE_SHADOW_OFFSET,
                )
            else:
                temp_path = normalize_for_instagram_carousel_secondary(
                    img_path,
                    output_filename=f"{titulo.replace(' ', '_')}_{idx}_ig.jpg",
                    folder=os.path.dirname(img_path),
                    target_size=IG_TARGET_SIZE,
                    corner_logo_path=IG_SQUARE_LOGO_PATH,
                    bottom_logo_path=IG_WATERMARK_PATH,
                )
            if temp_path:
                path_to_upload = temp_path

        uploaded = _upload_with_retry(
            path_to_upload,
            nombre,
            ig_key,
            media_store,
        )
        if uploaded and uploaded.source_url:
            imagenes_subidas.append(uploaded.source_url)
            temporary_media.append(uploaded.as_dict())
            if uploaded.provider == "wix":
                imagenes_file_id.append(uploaded.media_id)
        else:
            logger.warning("Error subiendo %s", img_path)

        if temp_path and temp_path != img_path:
            try:
                os.remove(temp_path)
            except Exception as exc:
                logger.warning("No se pudo eliminar temporal %s: %s", temp_path, exc)

        if temp_dir and img_path and os.path.abspath(img_path).startswith(os.path.abspath(temp_dir)):
            try:
                os.remove(img_path)
            except Exception as exc:
                logger.warning("No se pudo eliminar temporal %s: %s", img_path, exc)

    if not imagenes_subidas and not had_media_candidates:
        imagenes_subidas = noticia.get("imagenes_url", [])
    elif had_media_candidates and not imagenes_subidas:
        raise RuntimeError(
            "No se logro preparar media publica disponible para Instagram: "
            f"{titulo}"
        )

    return {
        "titulo": titulo,
        "texto_instagram": texto_completo,
        "imagenes_url": imagenes_subidas,
        "imagenes_file_id": imagenes_file_id,
        "temporary_media": temporary_media,
        "ig_key": ig_key,
        "wordpress_post_url": wordpress_post_url,
    }


def main():
    if not os.path.exists(BASE_PATH):
        logger.error("No existe la carpeta data: %s", BASE_PATH)
        return

    media_store = TemporaryMediaStore()

    archivos_noticias = [
        f for f in os.listdir(BASE_PATH)
        if f.startswith("nuevas_noticias_") and f.endswith(".json")
    ]
    queue_items = load_instagram_queue(QUEUE_PATH)

    usar_noticias_completas = False
    if not queue_items and not archivos_noticias:
        fallback = os.path.join(BASE_PATH, "Noticias_completas.json")
        if os.path.exists(fallback):
            archivos_noticias = ["Noticias_completas.json"]
            usar_noticias_completas = True
        else:
            logger.info("No se encontraron archivos de noticias.")
            return

    state = _load_state()
    blocked_body_keywords = load_blocked_body_keywords()

    if not queue_items and not REPROCESS_ALL and not usar_noticias_completas:
        archivos_noticias = [f for f in archivos_noticias if f not in state["processed_files"]]

    if not queue_items and not archivos_noticias:
        logger.info("No hay archivos nuevos para procesar.")
        return

    todas_noticias_instagram = []
    queue_remainder = []

    if queue_items:
        logger.info("Se encontraron %s noticias en cola de Instagram", len(queue_items))
        for idx, noticia in enumerate(queue_items, start=1):
            matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
            if matched_keywords:
                register_filtered_news(
                    noticia,
                    matched_keywords,
                    stage="instagram_queue",
                    source=noticia.get("source", ""),
                )
                logger.info(
                    "Item %s/%s omitido de Instagram por keyword en cuerpo: %s | %s",
                    idx,
                    len(queue_items),
                    noticia.get("titulo", ""),
                    ", ".join(matched_keywords),
                )
                continue
            try:
                post = _build_instagram_post(noticia, media_store)
                if post.get("imagenes_url"):
                    todas_noticias_instagram.append(post)
            except Exception as exc:
                logger.warning("Error en item de cola %s/%s: %s", idx, len(queue_items), exc)
                queue_remainder.append(noticia)
                if _is_temp_media_rate_limited(exc):
                    queue_remainder.extend(queue_items[idx:])
                    logger.warning(
                        "Se detiene Instagram formatter por rate limit de media temporal."
                    )
                    break

        save_instagram_queue(QUEUE_PATH, queue_remainder)

    if archivos_noticias:
        logger.info("Se encontraron %s archivos de noticias nuevos", len(archivos_noticias))

        media_rate_limited = False
        for archivo in archivos_noticias:
            ruta_json = os.path.join(BASE_PATH, archivo)
            logger.info("Procesando: %s", archivo)
            archivo_con_fallas = False

            try:
                noticias = load_json(ruta_json, default=[])
                if not isinstance(noticias, list):
                    logger.warning("Archivo invalido en %s, se ignora.", archivo)
                    continue

                procesadas_archivo = 0
                for noticia in noticias:
                    matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
                    if matched_keywords:
                        register_filtered_news(
                            noticia,
                            matched_keywords,
                            stage="instagram_file",
                            source=noticia.get("source", ""),
                        )
                        logger.info(
                            "Noticia omitida de Instagram por keyword en cuerpo: %s | %s",
                            noticia.get("titulo", ""),
                            ", ".join(matched_keywords),
                        )
                        continue
                    try:
                        post = _build_instagram_post(noticia, media_store)
                        if post.get("imagenes_url"):
                            todas_noticias_instagram.append(post)
                            procesadas_archivo += 1
                    except Exception as exc:
                        archivo_con_fallas = True
                        logger.warning("Error procesando noticia en %s: %s", archivo, exc)
                        if _is_temp_media_rate_limited(exc):
                            media_rate_limited = True
                            logger.warning(
                                "Se detiene procesamiento de archivos por rate limit de media temporal."
                            )
                            break

                logger.info("Procesadas: %s noticias", procesadas_archivo)
                if not usar_noticias_completas and not archivo_con_fallas:
                    state["processed_files"].append(archivo)
                    state["processed_files"] = list(dict.fromkeys(state["processed_files"]))
                    _save_state(state)
                elif archivo_con_fallas:
                    logger.warning(
                        "Archivo %s queda pendiente por fallas de media publica.",
                        archivo,
                    )
                if media_rate_limited:
                    break

            except Exception as e:
                logger.warning("Error en %s: %s", archivo, e)
                if _is_temp_media_rate_limited(e):
                    break

    todas_noticias_instagram = _dedupe_instagram_posts(todas_noticias_instagram)
    if not todas_noticias_instagram:
        logger.info("No hay noticias nuevas para Instagram tras procesar la cola.")
        return

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    archivo_salida = os.path.join(BASE_PATH, f"noticias_instagram_{timestamp}.json")

    save_json(archivo_salida, todas_noticias_instagram)

    logger.info("Archivo consolidado creado: %s", archivo_salida)
    logger.info("Total: %s noticias procesadas.", len(todas_noticias_instagram))


if __name__ == "__main__":
    main()
