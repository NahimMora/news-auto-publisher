import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraping.saltaGob.runtime import (
    build_session,
    load_config,
    merge_metrics,
    new_request_metrics,
    request_with_retries,
    sleep_random,
)
from utils.image_processor import optimize_image, process_image


def extraer_texto_limpio(element):
    if not element:
        return ""
    texto = element.get_text(separator=" ", strip=True)
    texto = re.sub(r"\s+", " ", texto)
    return texto.strip()


def _sanitize_filename(text):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", (text or "Sin_titulo")[:60].replace(" ", "_"))
    return safe or "Sin_titulo"


def _empty_news(url):
    return {
        "titulo": "",
        "url": url,
        "imagen": None,
        "imagen_optimizada": None,
        "imagenes_secundarias": [],
        "imagenes_url": [],
        "parrafos": [],
    }


def parse_noticia_html(html, url):
    soup = BeautifulSoup(html, "html.parser")

    titulo_tag = soup.find("h1", class_="h2 mt-0 font-weight-bold")
    titulo = extraer_texto_limpio(titulo_tag) if titulo_tag else "Sin titulo"

    subtitulo_tag = soup.find("p", class_="lead")
    subtitulo = extraer_texto_limpio(subtitulo_tag) if subtitulo_tag else None

    parrafos = []
    if subtitulo:
        parrafos.append(subtitulo)

    contenido_div = soup.find("div", class_="contenido")
    if contenido_div:
        for element in contenido_div.find_all(["p", "ul", "ol"]):
            if element.name == "p":
                classes = " ".join(element.get("class") or [])
                if any(cls in classes for cls in ["small", "texto-blanco", "color-rojo", "font-italic"]):
                    continue

                texto = extraer_texto_limpio(element)
                if texto and not texto.startswith("Fuente:"):
                    parrafos.append(texto)
                continue

            items = []
            for li in element.find_all("li"):
                texto_li = extraer_texto_limpio(li)
                if texto_li:
                    items.append(texto_li)
            if items:
                parrafos.append(
                    {
                        "tipo": "lista",
                        "estilo": "ordenada" if element.name == "ol" else "desordenada",
                        "items": items,
                    }
                )

    imagen_tag = soup.find("a", attrs={"data-fancybox": "group"})
    imagen_url = None
    if imagen_tag and imagen_tag.get("href"):
        imagen_url = urljoin(url, imagen_tag["href"].strip())

    noticia = _empty_news(url)
    noticia["titulo"] = titulo
    noticia["parrafos"] = parrafos
    noticia["imagenes_url"] = [imagen_url] if imagen_url else []
    return noticia


def _process_main_image(image_bytes, image_url, titulo, carpeta_imagenes):
    base_name = _sanitize_filename(titulo)
    nombre_original = f"{base_name}_original.jpg"
    nombre_optimizada = f"{base_name}_optimizada.jpg"

    imagen_local = process_image(
        image_url,
        nombre_original,
        carpeta_imagenes,
        image_bytes=image_bytes,
    )
    if not imagen_local:
        return None, None

    imagen_optimizada = optimize_image(
        imagen_local,
        nombre_optimizada,
        carpeta_imagenes,
        max_size_kb=50,
    )
    return imagen_local, imagen_optimizada


def _apply_request_summary(result, source):
    for key in (
        "ok",
        "status",
        "http_status",
        "error",
        "retry_after_seconds",
        "retry_after_raw",
    ):
        result[key] = source.get(key)
    return result


def scrap_noticia_with_status(url, carpeta_imagenes, session=None, config=None):
    config = config or load_config()
    session = session or build_session(config)

    started = time.perf_counter()
    request_metrics = new_request_metrics()
    result = {
        "ok": False,
        "status": "REQUEST_ERROR",
        "http_status": None,
        "error": None,
        "duration_seconds": 0.0,
        "request_count": 0,
        "timeouts": 0,
        "connection_errors": 0,
        "no_internet_count": 0,
        "http_403": 0,
        "http_429": 0,
        "http_5xx": 0,
        "retry_after_seconds": None,
        "retry_after_raw": None,
        "noticia": _empty_news(url),
        "images_attempted": 0,
        "images_success": 0,
        "images_failed": 0,
    }

    fetch_result = request_with_retries(
        session,
        url,
        timeout=config.note_timeout,
        retries=config.note_retries,
        config=config,
        stage_label=f"note {url}",
        allow_redirects=True,
    )
    merge_metrics(request_metrics, fetch_result)

    if not fetch_result.get("ok"):
        _apply_request_summary(result, fetch_result)
        result["noticia"] = _empty_news(url)
        result["duration_seconds"] = round(time.perf_counter() - started, 3)
        merge_metrics(result, request_metrics)
        return result

    response = fetch_result.get("response")
    final_url = fetch_result.get("final_url") or url

    try:
        noticia = parse_noticia_html(response.text if response else "", final_url)
    except Exception as exc:
        _apply_request_summary(result, fetch_result)
        result["ok"] = False
        result["status"] = "PARSER_ERROR"
        result["error"] = str(exc)
        result["noticia"] = _empty_news(final_url)
        result["duration_seconds"] = round(time.perf_counter() - started, 3)
        merge_metrics(result, request_metrics)
        return result

    result["noticia"] = noticia

    if not config.download_main_image:
        _apply_request_summary(result, fetch_result)
        result["ok"] = True
        result["status"] = "OK"
        result["duration_seconds"] = round(time.perf_counter() - started, 3)
        merge_metrics(result, request_metrics)
        return result

    imagen_url = (noticia.get("imagenes_url") or [None])[0]
    if not imagen_url:
        print(f"[WARN][SG] Nota sin imagen principal: {noticia.get('titulo') or final_url}")
        _apply_request_summary(result, fetch_result)
        result["ok"] = True
        result["status"] = "OK"
        result["duration_seconds"] = round(time.perf_counter() - started, 3)
        merge_metrics(result, request_metrics)
        return result

    sleep_random(
        f"before main image download | {noticia.get('titulo') or final_url}",
        config.delay_before_image_min,
        config.delay_before_image_max,
    )
    result["images_attempted"] = 1

    image_result = request_with_retries(
        session,
        imagen_url,
        timeout=config.image_timeout,
        retries=config.image_retries,
        config=config,
        stage_label=f"image {imagen_url}",
        allow_redirects=True,
    )
    merge_metrics(request_metrics, image_result)

    if image_result.get("ok"):
        imagen_local, imagen_optimizada = _process_main_image(
            image_result["response"].content,
            imagen_url,
            noticia.get("titulo"),
            carpeta_imagenes,
        )
        if imagen_local:
            noticia["imagen"] = imagen_local
            noticia["imagen_optimizada"] = imagen_optimizada
            result["images_success"] = 1
        else:
            result["images_failed"] = 1
            print(f"[WARN][SG] No se pudo procesar imagen principal: {imagen_url}")
    else:
        result["images_failed"] = 1
        severe_statuses = {
            "TIMEOUT",
            "CONNECTION_ERROR",
            "NO_INTERNET",
            "HTTP_403",
            "HTTP_429",
            "HTTP_5XX",
        }
        if image_result.get("status") in severe_statuses:
            _apply_request_summary(result, image_result)
            result["noticia"] = noticia
            result["duration_seconds"] = round(time.perf_counter() - started, 3)
            merge_metrics(result, request_metrics)
            return result

        print(
            "[WARN][SG] Imagen principal omitida por error no bloqueante: "
            f"{image_result.get('status')} | {image_result.get('error')}"
        )

    _apply_request_summary(result, fetch_result)
    result["noticia"] = noticia
    result["ok"] = True
    result["status"] = "OK"
    result["duration_seconds"] = round(time.perf_counter() - started, 3)
    merge_metrics(result, request_metrics)
    return result


def scrap_noticia(url, carpeta_imagenes):
    return scrap_noticia_with_status(url, carpeta_imagenes).get("noticia", _empty_news(url))
