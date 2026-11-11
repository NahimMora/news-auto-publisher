import os
import re
import sys
import json
import time
import hashlib
import logging
import mimetypes
from io import BytesIO
import requests
from PIL import Image
from decouple import config

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from facebook_token_manager import get_page_token
from utils.file_manager import load_json, save_json
from utils.instagram_queue import list_instagram_json_files
from utils.logging_setup import configure_logger
from utils.text_encoding import repair_mojibake
from utils.image_processor import (
    process_image,
    normalize_for_instagram_safe_frame,
    normalize_for_instagram_pink_card,
    normalize_for_instagram_carousel_secondary,
)
from utils.pipeline_resume import mark_stage_done
from pipeline.media_store import TemporaryMediaStore

# Config
PAGE_ID_P = config("FB_PAGE_ID_P")
IG_USER_ID = config("IG_PAGE_ID_P")
IG_STATUS_ACCESS_TOKEN = config("FB_LONG_LIVED_USER_TOKEN", default="")

DATA_PATH = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "ig_client.log")

logger = configure_logger(__name__, LOG_PATH, backup_count=5)

STATE_PATH = os.path.join(DATA_PATH, "ig_posted.json")
PENDING_PATH = os.path.join(DATA_PATH, "ig_pending_uploads.json")
FAILED_PATH = os.path.join(DATA_PATH, "ig_failed_uploads.json")
REQUEST_TIMEOUT = int(os.getenv("IG_REQUEST_TIMEOUT", "30"))
RETRY_COUNT = int(os.getenv("IG_REQUEST_RETRY_COUNT", "5"))
RETRY_SLEEP = int(os.getenv("IG_REQUEST_RETRY_SLEEP", "5"))
MAX_CAROUSEL = 10
POST_RETRY_COUNT = int(os.getenv("IG_POST_RETRY_COUNT", "2"))
POST_RETRY_SLEEP = int(os.getenv("IG_POST_RETRY_SLEEP", "5"))
IG_DAILY_WINDOW_SECONDS = int(os.getenv("IG_DAILY_WINDOW_SECONDS", str(24 * 60 * 60)))
IG_MAX_ITEMS_TO_PROCESS = int(os.getenv("IG_MAX_ITEMS_TO_PROCESS", "10"))
MEDIA_PREP_DIR = os.path.join(DATA_PATH, "ig_pending_media")
PIPELINE_RESUME_PATH = os.path.join(DATA_PATH, "pipeline_resume_state.json")
IG_TARGET_SIZE = tuple(map(int, os.getenv("IG_TARGET_SIZE", "1080,1350").split(",")))
IG_MIN_ASPECT_RATIO = float(os.getenv("IG_MIN_ASPECT_RATIO", "0.8"))
IG_MAX_ASPECT_RATIO = float(os.getenv("IG_MAX_ASPECT_RATIO", "1.91"))
TEMP_UPLOAD_RETRY_COUNT = int(os.getenv("IG_TEMP_UPLOAD_RETRY_COUNT", os.getenv("WIX_UPLOAD_RETRY_COUNT", "3")))
TEMP_UPLOAD_RETRY_SLEEP = int(os.getenv("IG_TEMP_UPLOAD_RETRY_SLEEP", os.getenv("WIX_UPLOAD_RETRY_SLEEP", "3")))
TEMP_MEDIA_PROVIDERS = {
    "r2",
    "wordpress",
    "wix",
}
IG_TEMP_MEDIA_FALLBACK_PROVIDERS = os.getenv(
    "IG_TEMP_MEDIA_FALLBACK_PROVIDERS",
    "r2",
)
IG_MEDIA_RECOVERY_MAX_REHOSTS = int(os.getenv("IG_MEDIA_RECOVERY_MAX_REHOSTS", str(MAX_CAROUSEL)))
IG_REBUILD_LAYOUT_ON_SOURCE_URLS = os.getenv("IG_REBUILD_LAYOUT_ON_SOURCE_URLS", "1") != "0"
IG_WATERMARK_PATH = os.getenv(
    "IG_WATERMARK_PATH",
    os.path.join(BASE_DIR, "data", "logo_HolaSalta.png"),
)
IG_SQUARE_LOGO_PATH = os.getenv(
    "IG_SQUARE_LOGO_PATH",
    os.path.join(BASE_DIR, "data", "logo_cuadrado.png"),
)
IG_FOOTER_LOGO_PATH = os.getenv(
    "IG_FOOTER_LOGO_PATH",
    os.path.join(BASE_DIR, "data", "www.HolaSalta.com.png"),
)
IG_SLIDE_ICON_PATH = os.getenv(
    "IG_SLIDE_ICON_PATH",
    os.path.join(BASE_DIR, "data", "icono_deslizar.png"),
)
IG_TITLE_FONT_PATH = os.getenv(
    "IG_TITLE_FONT_PATH",
    os.path.join(BASE_DIR, "data", "Anton-Regular.ttf"),
)
IG_TITLE_COLOR = tuple(map(int, os.getenv("IG_TITLE_COLOR", "255,255,255").split(",")))
IG_TITLE_SHADOW_COLOR = tuple(map(int, os.getenv("IG_TITLE_SHADOW_COLOR", "0,0,0").split(",")))
IG_TITLE_SHADOW_OFFSET = tuple(map(int, os.getenv("IG_TITLE_SHADOW_OFFSET", "3,3").split(",")))

session = requests.Session()
_page_access_token = None
_temporary_media_store = None


class TemporaryMediaRateLimitError(RuntimeError):
    pass


IMAGE_FETCH_HEADERS = {
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "User-Agent": os.getenv(
        "IG_MEDIA_FETCH_USER_AGENT",
        "Mozilla/5.0 (compatible; HolaSaltaInstagramPublisher/1.0)",
    ),
}


def _load_state():
    data = load_json(STATE_PATH, default={"posted": {}})
    if not isinstance(data, dict):
        logger.warning("Estado IG invalido, se reconstituye vacio.")
        return {"posted": {}}
    posted = data.get("posted")
    data["posted"] = posted if isinstance(posted, dict) else {}
    return data


def _save_state(state):
    try:
        save_json(STATE_PATH, state)
    except Exception as exc:
        logger.warning("No se pudo guardar estado: %s", exc)


def _load_failed_state():
    data = load_json(FAILED_PATH, default={"failed": {}})
    if not isinstance(data, dict):
        logger.warning("Estado de fallas IG invalido, se reconstituye vacio.")
        return {"failed": {}}
    failed = data.get("failed")
    data["failed"] = failed if isinstance(failed, dict) else {}
    return data


def _save_failed_state(state):
    try:
        save_json(FAILED_PATH, state)
    except Exception as exc:
        logger.warning("No se pudo guardar fallas IG: %s", exc)


def _make_post_key(caption, imagenes):
    payload = {"caption": caption, "imagenes": imagenes}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def _dedupe_pending_posts(posts, posted_state=None, failed_state=None):
    posted_keys = set((posted_state or {}).get("posted", {}).keys())
    failed_keys = set((failed_state or {}).get("failed", {}).keys())
    deduped = []
    seen = set()

    for post in posts or []:
        if not isinstance(post, dict):
            continue

        normalized = dict(post)
        normalized["caption"] = repair_mojibake(normalized.get("caption") or "")
        normalized["titulo"] = repair_mojibake(normalized.get("titulo") or "")
        if "texto_instagram" in normalized:
            normalized["texto_instagram"] = repair_mojibake(normalized.get("texto_instagram") or "")
        if isinstance(normalized.get("imagenes"), str):
            normalized["imagenes"] = [normalized["imagenes"]]

        post_key = normalized.get("ig_key")
        if not post_key:
            post_key = _make_post_key(normalized.get("caption") or "", normalized.get("imagenes") or [])

        if post_key in posted_keys or post_key in failed_keys or post_key in seen:
            continue

        normalized["ig_key"] = post_key
        deduped.append(normalized)
        seen.add(post_key)

    return deduped


def _load_pending_payload():
    if not os.path.exists(PENDING_PATH):
        return None
    data = load_json(PENDING_PATH, default={})
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("pending"), list):
        data["pending"] = []
    return data


def _save_pending(posts, reason, retry_after=None):
    deduped = _dedupe_pending_posts(posts)
    if not deduped:
        if os.path.exists(PENDING_PATH):
            try:
                os.remove(PENDING_PATH)
            except OSError as exc:
                logger.warning("No se pudo eliminar pendientes vacios: %s", exc)
        return

    payload = {
        "reason": reason,
        "created_at": int(time.time()),
        "count": len(deduped),
        "pending": deduped,
    }
    if retry_after is not None:
        payload["retry_after"] = int(retry_after)
    try:
        save_json(PENDING_PATH, payload)
        logger.warning("Pendientes guardados en %s (%s items).", PENDING_PATH, len(deduped))
    except Exception as exc:
        logger.warning("No se pudo guardar pendientes: %s", exc)


def _build_pending_post(noticia):
    caption = repair_mojibake(noticia.get("texto_instagram") or "")
    titulo = repair_mojibake(noticia.get("titulo") or "")
    imgs = noticia.get("imagenes_url", [])
    if isinstance(imgs, str):
        imagenes = [imgs]
    elif isinstance(imgs, list):
        imagenes = imgs
    else:
        imagenes = []

    if len(imagenes) > MAX_CAROUSEL:
        imagenes = imagenes[:MAX_CAROUSEL]

    if not imagenes:
        return None

    post_key = noticia.get("ig_key") or _make_post_key(caption, imagenes)
    return {
        "ig_key": post_key,
        "titulo": titulo,
        "caption": caption,
        "imagenes": imagenes,
        "temporary_media": noticia.get("temporary_media") or [],
        "wordpress_post_url": noticia.get("wordpress_post_url") or "",
    }


def _load_file_posts(posted_state, failed_state=None):
    seen = set()
    pending = []
    failed_keys = set((failed_state or {}).get("failed", {}).keys())
    archivos = list_instagram_json_files(DATA_PATH)

    for archivo in archivos:
        ruta = os.path.join(DATA_PATH, archivo)
        logger.info("Procesando archivo Instagram: %s", archivo)

        try:
            with open(ruta, "r", encoding="utf-8") as f:
                noticias = json.load(f)
        except Exception as exc:
            logger.warning("No se pudo leer %s: %s", archivo, exc)
            continue

        agregadas = 0
        omitidas = 0
        for noticia in noticias:
            post = _build_pending_post(noticia)
            if not post:
                continue
            if (
                post["ig_key"] in posted_state["posted"]
                or post["ig_key"] in failed_keys
                or post["ig_key"] in seen
            ):
                omitidas += 1
                continue
            pending.append(post)
            seen.add(post["ig_key"])
            agregadas += 1

        logger.info(
            "Archivo %s | pendientes agregados: %s | omitidos ya publicados/duplicados: %s",
            archivo,
            agregadas,
            omitidas,
        )

    return pending


def _get_temporary_media_store():
    global _temporary_media_store
    if _temporary_media_store is None:
        _temporary_media_store = TemporaryMediaStore()
    return _temporary_media_store


def _get_page_access_token():
    global _page_access_token
    if _page_access_token is None:
        _page_access_token = get_page_token(PAGE_ID_P)
    return _page_access_token


def _is_wix_media_url(url):
    return isinstance(url, str) and "static.wixstatic.com" in url


def _is_r2_temp_media_url(url):
    return isinstance(url, str) and "/instagram-temp/" in url


def _parse_temp_media_providers(raw_value, default=None):
    raw_items = []
    if raw_value:
        raw_items = str(raw_value).split(",")
    elif default:
        raw_items = list(default)

    providers = []
    for item in raw_items:
        provider = str(item or "").strip().lower()
        if provider == "off":
            continue
        if provider not in TEMP_MEDIA_PROVIDERS:
            logger.warning("Proveedor temporal IG ignorado: %s", provider)
            continue
        if provider not in providers:
            providers.append(provider)
    return providers


def _default_temp_media_providers():
    providers = _parse_temp_media_providers(os.getenv("IG_TEMP_MEDIA_PROVIDERS", ""), ["r2"])
    return providers or ["r2"]


def _temporary_provider_for_url(post, url):
    if _is_r2_temp_media_url(url):
        return "r2"
    if _is_wix_media_url(url):
        return "wix"
    if isinstance(url, str) and "/wp-content/uploads/" in url:
        return "wordpress"
    for item in post.get("temporary_media") or []:
        if not isinstance(item, dict):
            continue
        if item.get("source_url") == url:
            provider = str(item.get("provider") or "").strip().lower()
            if provider in TEMP_MEDIA_PROVIDERS:
                return provider
    return ""


def _recovery_temp_media_providers(post, failed_url):
    current_provider = _temporary_provider_for_url(post, failed_url)
    configured = _parse_temp_media_providers(IG_TEMP_MEDIA_FALLBACK_PROVIDERS, ["r2"])
    if not configured:
        configured = _default_temp_media_providers()

    ordered = [provider for provider in configured if provider != current_provider]
    ordered.extend(provider for provider in configured if provider == current_provider)
    return ordered or _default_temp_media_providers()


def _is_prepared_temporary_url(post, url):
    if _is_r2_temp_media_url(url):
        return True
    if _is_wix_media_url(url):
        return True
    for item in post.get("temporary_media") or []:
        if isinstance(item, dict) and item.get("source_url") == url:
            return True
    return False


def _is_supported_instagram_ratio(width, height):
    if not width or not height:
        return False
    ratio = width / height
    return IG_MIN_ASPECT_RATIO <= ratio <= IG_MAX_ASPECT_RATIO


def _is_temporary_media_rate_limit_error(exc):
    return "temporary_media_rate_limited" in str(exc).lower()


def _upload_prepared_media(file_path, file_name, ig_key, providers=None):
    provider_order = _parse_temp_media_providers("", providers) if providers else _default_temp_media_providers()
    for provider in provider_order:
        for attempt in range(1, TEMP_UPLOAD_RETRY_COUNT + 1):
            try:
                media = _get_temporary_media_store().upload(
                    file_path,
                    file_name=file_name,
                    ig_key=ig_key,
                    provider=provider,
                )
                if media.source_url:
                    logger.info(
                        "Upload temporal IG OK provider=%s media_id=%s",
                        media.provider,
                        media.media_id,
                    )
                    return media.source_url
            except Exception as exc:
                logger.warning(
                    "Upload temporal IG provider=%s fallido %s/%s: %s",
                    provider,
                    attempt,
                    TEMP_UPLOAD_RETRY_COUNT,
                    exc,
                )
                if _is_temporary_media_rate_limit_error(exc):
                    raise TemporaryMediaRateLimitError(str(exc)) from exc
            time.sleep(TEMP_UPLOAD_RETRY_SLEEP)
    return None


def _inspect_remote_image(url):
    try:
        resp = session.get(url, timeout=REQUEST_TIMEOUT, headers=IMAGE_FETCH_HEADERS)
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")
        with Image.open(BytesIO(resp.content)) as img:
            width, height = img.size
            image_format = img.format or ""
        return {
            "content_type": content_type,
            "format": image_format,
            "width": width,
            "height": height,
            "ratio_ok": _is_supported_instagram_ratio(width, height),
        }
    except Exception as exc:
        logger.warning("No se pudo inspeccionar imagen %s: %s", url, exc)
        return None


def _extract_title_from_caption(caption):
    for line in str(caption or "").splitlines():
        line = line.strip()
        if line:
            return _sanitize_layout_title(line)[:120]
    return "Instagram"


def _sanitize_layout_title(title):
    cleaned = str(title or "").strip()
    cleaned = re.sub(r"^[^\wÁÉÍÓÚáéíóúÑñÜü0-9#]+", "", cleaned, flags=re.UNICODE)
    return cleaned.strip() or "Instagram"


def _build_layout_image(source_path, post_key, image_idx, title_text, is_primary, has_multiple):
    if not IG_REBUILD_LAYOUT_ON_SOURCE_URLS:
        return None

    layout_name = f"{post_key}_{image_idx}_layout.jpg"
    layout_title = _sanitize_layout_title(title_text)

    if is_primary:
        return normalize_for_instagram_pink_card(
            source_path,
            output_filename=layout_name,
            folder=MEDIA_PREP_DIR,
            target_size=IG_TARGET_SIZE,
            corner_logo_path=IG_SQUARE_LOGO_PATH,
            slide_icon_path=IG_SLIDE_ICON_PATH if has_multiple else None,
            center_logo_path=IG_WATERMARK_PATH,
            footer_logo_path=IG_FOOTER_LOGO_PATH,
            title_text=layout_title,
            title_font_path=IG_TITLE_FONT_PATH,
            title_color=IG_TITLE_COLOR,
            title_shadow_color=IG_TITLE_SHADOW_COLOR,
            title_shadow_offset=IG_TITLE_SHADOW_OFFSET,
        )

    return normalize_for_instagram_carousel_secondary(
        source_path,
        output_filename=layout_name,
        folder=MEDIA_PREP_DIR,
        target_size=IG_TARGET_SIZE,
        corner_logo_path=IG_SQUARE_LOGO_PATH,
        bottom_logo_path=IG_WATERMARK_PATH,
    )


def _normalize_image_url_for_instagram(
    url,
    post_key,
    image_idx,
    title_text,
    is_primary,
    has_multiple,
    providers=None,
):
    os.makedirs(MEDIA_PREP_DIR, exist_ok=True)
    base_name = f"{post_key}_{image_idx}"
    source_path = process_image(
        url,
        f"{base_name}_src.jpg",
        MEDIA_PREP_DIR,
        max_width=1080,
        session=session,
        timeout=REQUEST_TIMEOUT,
        headers=IMAGE_FETCH_HEADERS,
    )
    if not source_path:
        return None

    normalized_path = _build_layout_image(
        source_path,
        post_key,
        image_idx,
        title_text,
        is_primary=is_primary,
        has_multiple=has_multiple,
    )
    if not normalized_path:
        normalized_path = normalize_for_instagram_safe_frame(
            source_path,
            output_filename=f"{base_name}_ig.jpg",
            folder=MEDIA_PREP_DIR,
            target_size=IG_TARGET_SIZE,
        )
    if not normalized_path:
        try:
            os.remove(source_path)
        except OSError:
            pass
        return None

    extension = mimetypes.guess_extension("image/jpeg") or ".jpg"
    upload_name = f"{base_name}{extension}"
    try:
        public_url = _upload_prepared_media(normalized_path, upload_name, post_key, providers=providers)
    finally:
        for temp_path in (source_path, normalized_path):
            try:
                if temp_path and os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass

    if public_url:
        logger.info(
            "Imagen preparada para Instagram: %s -> %s (%s)",
            url,
            public_url,
            title_text,
        )
    return public_url


def _prepare_post_images(post, force_all=False):
    post_copy = dict(post)
    imagenes = post_copy.get("imagenes") or []
    if isinstance(imagenes, str):
        imagenes = [imagenes]
    imagenes = [img for img in imagenes if img]
    if not imagenes:
        post_copy["imagenes"] = []
        return post_copy

    title_text = _sanitize_layout_title(post_copy.get("titulo") or _extract_title_from_caption(post_copy.get("caption", "")))
    normalized_urls = []
    image_infos = []
    force_normalize_all = force_all or any(
        not _is_prepared_temporary_url(post_copy, url)
        for url in imagenes
    )

    for url in imagenes:
        if force_normalize_all:
            image_infos.append(None)
            continue
        info = _inspect_remote_image(url)
        image_infos.append(info)
        if not info or not info["ratio_ok"]:
            force_normalize_all = len(imagenes) > 1

    for idx, (url, image_info) in enumerate(zip(imagenes, image_infos), start=1):
        should_normalize = force_normalize_all or not _is_prepared_temporary_url(post_copy, url)
        is_primary = idx == 1

        if image_info and not image_info["ratio_ok"]:
            logger.warning(
                "Imagen con aspect ratio no soportado para Instagram (%sx%s): %s",
                image_info["width"],
                image_info["height"],
                url,
            )
            should_normalize = True

        if image_info is None:
            should_normalize = True

        if should_normalize:
            try:
                normalized_url = _normalize_image_url_for_instagram(
                    url,
                    post_copy["ig_key"],
                    idx,
                    title_text,
                    is_primary=is_primary,
                    has_multiple=len(imagenes) > 1,
                )
            except TemporaryMediaRateLimitError:
                post_copy["_rate_limited"] = True
                post_copy["imagenes"] = normalized_urls + imagenes[idx - 1 :]
                return post_copy
            if normalized_url:
                normalized_urls.append(normalized_url)
                continue
            logger.warning("No se pudo normalizar %s, se usara la URL original.", url)

        normalized_urls.append(url)

    post_copy["imagenes"] = normalized_urls
    return post_copy


def _request_json(method, url, params=None, data=None):
    for attempt in range(1, RETRY_COUNT + 1):
        try:
            resp = session.request(
                method,
                url,
                params=params,
                data=data,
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
            return resp.json()
        except ValueError:
            logger.error("Respuesta no JSON: %s", resp.text[:300])
            return None

    return None


def _is_rate_limit_error(result):
    if not result or "error" not in result:
        return False
    err = result.get("error", {})
    return err.get("code") == 9 and err.get("error_subcode") == 2207042


def _is_aspect_ratio_error(result):
    if not result or "error" not in result:
        return False
    err = result.get("error", {})
    return err.get("code") == 36003 and err.get("error_subcode") == 2207009


def _is_non_retryable_media_error(result):
    if not result or "error" not in result:
        return False

    err = result.get("error", {})
    if err.get("code") == 9004 or err.get("error_subcode") == 2207052:
        return True

    message = " ".join(
        str(err.get(key, ""))
        for key in ("message", "error_user_title", "error_user_msg")
    ).lower()
    return (
        "only photo or video can be accepted as media type" in message
        or "no se ha podido recuperar el contenido multimedia" in message
    )


def _summarize_error(result):
    if not isinstance(result, dict):
        return {}

    err = result.get("error", {})
    if not isinstance(err, dict):
        return {}

    summary = {}
    for key in (
        "message",
        "type",
        "code",
        "error_subcode",
        "error_user_title",
        "error_user_msg",
        "fbtrace_id",
    ):
        value = err.get(key)
        if value not in (None, ""):
            summary[key] = value

    failed_url = result.get("_failed_url")
    if failed_url:
        summary["failed_url"] = failed_url

    return summary


def _record_failed_post(failed_state, post, reason, error=None):
    failed_posts = failed_state.setdefault("failed", {})
    post_key = post.get("ig_key")
    if not post_key:
        return

    failed_posts[post_key] = {
        "titulo": post.get("titulo") or "",
        "caption": post.get("caption") or "",
        "imagenes": post.get("imagenes") or [],
        "reason": reason,
        "error": _summarize_error(error),
        "updated_at": int(time.time()),
    }
    logger.warning(
        "Post de Instagram marcado como falla permanente: %s (%s)",
        post.get("titulo") or post_key,
        reason,
    )


def _remove_post_from_instagram_files(post_key):
    removed_posts = 0
    touched_files = 0

    for archivo in list_instagram_json_files(DATA_PATH):
        ruta = os.path.join(DATA_PATH, archivo)
        posts = load_json(ruta, default=[])
        if not isinstance(posts, list):
            continue

        filtered = []
        removed_here = 0

        for post in posts:
            current_key = post.get("ig_key")
            if current_key == post_key:
                removed_here += 1
                continue
            filtered.append(post)

        if not removed_here:
            continue

        touched_files += 1
        removed_posts += removed_here

        try:
            if filtered:
                save_json(ruta, filtered)
                logger.warning(
                    "Se removio %s post fallido de %s. Quedan %s items.",
                    removed_here,
                    archivo,
                    len(filtered),
                )
            else:
                os.remove(ruta)
                logger.warning("Archivo Instagram eliminado tras falla permanente: %s", archivo)
        except Exception as exc:
            logger.warning("No se pudo depurar %s tras falla permanente: %s", archivo, exc)

    return removed_posts, touched_files


def _prune_failed_posts_from_source_files(failed_state):
    failed_posts = failed_state.get("failed", {})
    if not isinstance(failed_posts, dict):
        return

    for post_key in list(failed_posts.keys()):
        _remove_post_from_instagram_files(post_key)


def _replace_image_url(post, old_url, new_url):
    imagenes = post.get("imagenes") or []
    replaced = False
    updated = []
    for url in imagenes:
        if url == old_url:
            updated.append(new_url)
            replaced = True
        else:
            updated.append(url)
    if replaced:
        post["imagenes"] = updated
    return replaced


def _recover_invalid_media_url(post, failed_url):
    imagenes = post.get("imagenes") or []
    if not failed_url or failed_url not in imagenes:
        return False

    post_key = post.get("ig_key") or "sin_clave"
    image_idx = imagenes.index(failed_url) + 1
    title_text = _sanitize_layout_title(
        post.get("titulo") or _extract_title_from_caption(post.get("caption", ""))
    )
    providers = _recovery_temp_media_providers(post, failed_url)

    logger.warning(
        "Meta rechazo media IG. Se rehosteara %s con proveedores: %s",
        failed_url,
        ",".join(providers),
    )
    recovered_url = _normalize_image_url_for_instagram(
        failed_url,
        post_key,
        image_idx,
        title_text,
        is_primary=image_idx == 1,
        has_multiple=len(imagenes) > 1,
        providers=providers,
    )
    if not recovered_url or recovered_url == failed_url:
        return False

    replaced = _replace_image_url(post, failed_url, recovered_url)
    if replaced:
        logger.warning("Media IG rehosteada tras rechazo de Meta: %s -> %s", failed_url, recovered_url)
    return replaced


def _publish_with_retry(post):
    imagenes = post.get("imagenes") or []
    caption = repair_mojibake(post.get("caption") or "")
    post["caption"] = caption
    if "titulo" in post:
        post["titulo"] = repair_mojibake(post.get("titulo") or "")
    post_key = post.get("ig_key") or "sin_clave"
    normalized_after_error = False
    recovered_invalid_urls = set()
    recovery_count = 0
    media_adjustments = 0
    media_adjustment_limit = max(MAX_CAROUSEL * 2, POST_RETRY_COUNT)
    generic_attempts = 0

    while generic_attempts < POST_RETRY_COUNT:
        if len(imagenes) == 1:
            result = subir_imagen_unica(imagenes[0], caption)
        else:
            result = subir_carrusel(imagenes, caption)

        if result and result.get("id"):
            return result

        if _is_rate_limit_error(result):
            logger.error("Rate limit detectado: %s", result)
            return {"rate_limited": True}

        if _is_aspect_ratio_error(result) and not normalized_after_error:
            logger.warning(
                "Meta rechazo la imagen por aspect ratio. Se normalizara y reintentara: %s",
                post_key,
            )
            prepared_post = _prepare_post_images(post, force_all=True)
            prepared_images = prepared_post.get("imagenes") or []
            if prepared_images and prepared_images != imagenes:
                post.update(prepared_post)
                imagenes = prepared_images
                normalized_after_error = True
                continue

        if _is_non_retryable_media_error(result):
            failed_url = result.get("_failed_url")
            if (
                failed_url
                and failed_url in imagenes
                and failed_url not in recovered_invalid_urls
                and recovery_count < IG_MEDIA_RECOVERY_MAX_REHOSTS
            ):
                recovered_invalid_urls.add(failed_url)
                recovery_count += 1
                try:
                    recovered = _recover_invalid_media_url(post, failed_url)
                except TemporaryMediaRateLimitError as exc:
                    logger.error("Rate limit preparando media IG: %s", exc)
                    return {"rate_limited": True, "error": str(exc)}
                if recovered:
                    imagenes = post.get("imagenes") or []
                    media_adjustments += 1
                    if media_adjustments > media_adjustment_limit:
                        logger.error("Demasiados ajustes de media IG para %s", post_key)
                        return {
                            "failed_permanently": True,
                            "reason": "invalid_media",
                            "error": result,
                        }
                    continue

            if failed_url and len(imagenes) > 1 and failed_url in imagenes:
                logger.warning(
                    "Se excluira la imagen invalida del carrusel y se reintentara: %s",
                    failed_url,
                )
                imagenes = [img for img in imagenes if img != failed_url]
                post["imagenes"] = imagenes
                if imagenes:
                    media_adjustments += 1
                    if media_adjustments > media_adjustment_limit:
                        logger.error("Demasiados ajustes de media IG para %s", post_key)
                        return {
                            "failed_permanently": True,
                            "reason": "invalid_media",
                            "error": result,
                        }
                    continue

            logger.error("Error de media no reintentable: %s", result)
            return {
                "failed_permanently": True,
                "reason": "invalid_media",
                "error": result,
            }

        generic_attempts += 1
        logger.warning("Fallo publicacion intento %s/%s", generic_attempts, POST_RETRY_COUNT)
        if generic_attempts < POST_RETRY_COUNT:
            time.sleep(POST_RETRY_SLEEP)

    return None


def esperar_media_listo(media_id, access_token, max_retries=15):
    last_response = None
    status_access_token = IG_STATUS_ACCESS_TOKEN or access_token

    for attempt in range(1, max_retries + 1):
        r = _request_json(
            "GET",
            f"https://graph.facebook.com/v24.0/{media_id}",
            params={"fields": "status_code,status", "access_token": status_access_token},
        )

        if not r:
            logger.warning(
                "Sin respuesta consultando estado de media %s (intento %s/%s).",
                media_id,
                attempt,
                max_retries,
            )
            time.sleep(2)
            continue

        if isinstance(r, dict):
            last_response = dict(r)
        else:
            last_response = {"raw_response": str(r)}

        if isinstance(r, dict) and r.get("error"):
            logger.error("Error consultando estado de media %s: %s", media_id, r)
            return r

        estado = r.get("status_code")
        logger.info(
            "Estado media %s intento %s/%s: %s",
            media_id,
            attempt,
            max_retries,
            estado or "SIN_STATUS",
        )

        if estado == "FINISHED":
            return True
        if estado == "ERROR":
            logger.error("Error procesando media: %s", r)
            return r

        time.sleep(2)

    timeout_result = last_response or {}
    if isinstance(timeout_result, dict):
        timeout_result = dict(timeout_result)
        timeout_result.setdefault("status_code", timeout_result.get("status_code") or "TIMEOUT")
        timeout_result["_media_id"] = media_id
        timeout_result["_wait_attempts"] = max_retries
    return timeout_result


def subir_imagen_unica(url_img, caption):
    access_token = _get_page_access_token()
    res = _request_json(
        "POST",
        f"https://graph.facebook.com/v24.0/{IG_USER_ID}/media",
        data={"image_url": url_img, "caption": caption, "access_token": access_token},
    )

    if not res:
        return None

    media_id = res.get("id")
    if not media_id:
        logger.error("Error creando media: %s", res)
        if isinstance(res, dict):
            res = dict(res)
            res.setdefault("_failed_url", url_img)
        return res

    listo = esperar_media_listo(media_id, access_token)
    if listo is not True:
        if isinstance(listo, dict):
            listo = dict(listo)
            listo.setdefault("_failed_url", url_img)
            logger.error("Media no listo: %s", listo)
            return listo
        logger.error("Media no listo. Cancelado.")
        return None

    publish = _request_json(
        "POST",
        f"https://graph.facebook.com/v24.0/{IG_USER_ID}/media_publish",
        data={"creation_id": media_id, "access_token": access_token},
    )

    logger.info("Resultado publicar: %s", publish)
    return publish


def subir_carrusel(urls, caption):
    access_token = _get_page_access_token()
    children = []

    for url in urls:
        res = _request_json(
            "POST",
            f"https://graph.facebook.com/v24.0/{IG_USER_ID}/media",
            data={
                "image_url": url,
                "is_carousel_item": "true",
                "access_token": access_token,
            },
        )

        if not res:
            return None

        media_id = res.get("id")
        if not media_id:
            logger.error("Error subiendo item: %s", res)
            if isinstance(res, dict):
                res = dict(res)
                res.setdefault("_failed_url", url)
            return res

        wait_result = esperar_media_listo(media_id, access_token)
        if wait_result is not True:
            logger.error("Error procesando item del carrusel.")
            if isinstance(wait_result, dict):
                wait_result = dict(wait_result)
                wait_result.setdefault("_failed_url", url)
            return wait_result

        children.append(media_id)

    res = _request_json(
        "POST",
        f"https://graph.facebook.com/v24.0/{IG_USER_ID}/media",
        data={
            "caption": caption,
            "media_type": "CAROUSEL",
            "children": ",".join(children),
            "access_token": access_token,
        },
    )

    if not res:
        return None

    carousel_id = res.get("id")
    if not carousel_id:
        logger.error("Error creando carrusel: %s", res)
        return res

    wait_result = esperar_media_listo(carousel_id, access_token)
    if wait_result is not True:
        logger.error("Error procesando carrusel.")
        return wait_result

    publish = _request_json(
        "POST",
        f"https://graph.facebook.com/v24.0/{IG_USER_ID}/media_publish",
        data={"creation_id": carousel_id, "access_token": access_token},
    )

    logger.info("Resultado publicar: %s", publish)
    return publish


def _build_publish_queue(state, failed_state):
    queue = []
    seen = set()

    pending_payload = _load_pending_payload()
    if pending_payload and pending_payload.get("pending"):
        pending_posts = _dedupe_pending_posts(pending_payload["pending"], state, failed_state)
        if pending_posts:
            queue.extend(pending_posts)
            seen.update(post["ig_key"] for post in pending_posts)
            logger.info(
                "Se encontraron %s pendientes de Instagram para reintentar primero (motivo: %s)",
                len(pending_posts),
                pending_payload.get("reason", "desconocido"),
            )

    for post in _load_file_posts(state, failed_state):
        if post["ig_key"] in seen:
            continue
        queue.append(post)
        seen.add(post["ig_key"])

    return queue


def _is_retry_after_active(payload):
    if not isinstance(payload, dict) or payload.get("reason") != "rate_limited":
        return False
    try:
        return int(payload.get("retry_after") or 0) > int(time.time())
    except (TypeError, ValueError):
        return False


def _count_recent_posts(posted_state, window_seconds):
    threshold = int(time.time()) - window_seconds
    posted = posted_state.get("posted", {})
    if not isinstance(posted, dict):
        return 0
    return sum(1 for ts in posted.values() if isinstance(ts, (int, float)) and ts >= threshold)


def _compute_retry_after_for_limit(posted_state, limit, window_seconds):
    if limit <= 0:
        return None

    threshold = int(time.time()) - window_seconds
    posted = posted_state.get("posted", {})
    if not isinstance(posted, dict):
        return None

    recent_timestamps = sorted(
        [ts for ts in posted.values() if isinstance(ts, (int, float)) and ts >= threshold],
        reverse=True,
    )
    if len(recent_timestamps) < limit:
        return None

    return int(recent_timestamps[limit - 1] + window_seconds + 1)


if __name__ == "__main__":
    try:
        archivos = list_instagram_json_files(DATA_PATH)
        pending_payload = _load_pending_payload()
        if not archivos and not pending_payload:
            logger.info("No se encontraron archivos de noticias.")
            sys.exit(0)

        state = _load_state()
        failed_state = _load_failed_state()
        _prune_failed_posts_from_source_files(failed_state)
        queue = _build_publish_queue(state, failed_state)
        if not queue:
            logger.info("No hay noticias pendientes para Instagram.")
            _save_pending([], "empty")
            sys.exit(0)

        logger.info("Cola final de Instagram: %s publicaciones pendientes", len(queue))

        recent_posts = _count_recent_posts(state, IG_DAILY_WINDOW_SECONDS)
        logger.info(
            "Publicacion IG: maximo por corrida=%s | publicadas ultimas %sh=%s | cola actual=%s",
            IG_MAX_ITEMS_TO_PROCESS if IG_MAX_ITEMS_TO_PROCESS > 0 else "sin limite",
            IG_DAILY_WINDOW_SECONDS // 3600,
            recent_posts,
            len(queue),
        )

        published_this_run = 0
        for idx, post in enumerate(queue):
            if IG_MAX_ITEMS_TO_PROCESS > 0 and published_this_run >= IG_MAX_ITEMS_TO_PROCESS:
                logger.info(
                    "Se alcanzo el limite de publicaciones en esta corrida (%s).",
                    IG_MAX_ITEMS_TO_PROCESS,
                )
                _save_pending(queue[idx:], "max_items_per_run")
                break

            post_key = post["ig_key"]
            if post_key in state["posted"]:
                logger.info("Post ya publicado, se omite.")
                continue

            prepared_post = _prepare_post_images(post)
            queue[idx] = prepared_post
            if prepared_post.get("_rate_limited"):
                logger.warning("Se detiene la publicacion por rate limit preparando media temporal.")
                _save_pending(queue[idx:], "rate_limited")
                break
            imagenes = prepared_post.get("imagenes") or []
            if len(imagenes) > MAX_CAROUSEL:
                logger.warning("Carrusel con %s imagenes, limitando a %s", len(imagenes), MAX_CAROUSEL)
                prepared_post["imagenes"] = imagenes[:MAX_CAROUSEL]
                imagenes = prepared_post["imagenes"]
                queue[idx] = prepared_post

            if not imagenes:
                logger.warning("No hay imagenes. Se marca como falla permanente.")
                _record_failed_post(failed_state, prepared_post, "no_valid_images")
                _save_failed_state(failed_state)
                _remove_post_from_instagram_files(post_key)
                continue

            result = _publish_with_retry(prepared_post)
            if result and result.get("rate_limited"):
                logger.warning("Se detiene la publicacion por rate limit.")
                _save_pending(queue[idx:], "rate_limited")
                break

            if result and result.get("failed_permanently"):
                _record_failed_post(
                    failed_state,
                    prepared_post,
                    result.get("reason") or "permanent_error",
                    result.get("error"),
                )
                _save_failed_state(failed_state)
                _remove_post_from_instagram_files(post_key)
                continue

            if result and result.get("id"):
                state["posted"][post_key] = int(time.time())
                _save_state(state)
                try:
                    _get_temporary_media_store().mark_consumed(
                        post_key,
                        timestamp=state["posted"][post_key],
                    )
                except Exception as exc:
                    logger.warning(
                        "No se pudo marcar media temporal consumida para %s: %s",
                        post_key,
                        exc,
                    )
                published_this_run += 1
                mark_stage_done(
                    PIPELINE_RESUME_PATH,
                    post,
                    "instagram_done",
                    {"instagram_id": result.get("id")},
                )

            logger.info("Esperando 30 segundos antes del siguiente...")
            time.sleep(30)
        else:
            _save_pending([], "completed")

    except Exception as e:
        logger.exception("ERROR inesperado: %s", e)
