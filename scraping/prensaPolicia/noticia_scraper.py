import re
from urllib.parse import urlparse

import requests
import urllib3
from bs4 import BeautifulSoup

from utils.image_processor import optimize_image, process_image
from .crop_proportionally import crop_height_proportionally

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36"
    )
}


def _sanitize_filename(text):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", (text or "Sin_titulo")[:60].replace(" ", "_"))
    return safe or "Sin_titulo"


def _clean_text(value):
    if not value:
        return ""
    text = str(value).replace("\r", "\n")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_post_id(soup):
    body = soup.find("body")
    classes = body.get("class", []) if body else []
    for class_name in classes:
        match = re.fullmatch(r"postid-(\d+)", str(class_name))
        if match:
            return match.group(1)
    return None


def _find_main_article(soup):
    post_id = _extract_post_id(soup)
    if post_id:
        article = soup.select_one(f"article.post-{post_id}:not(.wp-block-post)")
        if article:
            return article

    for article in soup.select("main.site-main article.post"):
        classes = article.get("class", [])
        if "wp-block-post" in classes:
            continue
        return article

    return None


def _extract_title(soup, article):
    selectors = [
        "main.site-main .hero-section h1.page-title",
        "h1.page-title",
        "article h1.entry-title",
        "article h1",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        title = _clean_text(node.get_text(" ", strip=True))
        if title:
            return title

    if article:
        title_node = article.find(["h1", "h2"])
        if title_node:
            title = _clean_text(title_node.get_text(" ", strip=True))
            if title:
                return title

    page_title = soup.find("title")
    if page_title:
        title = _clean_text(page_title.get_text(" ", strip=True))
        if title:
            normalized = title.replace("\u2013", "-")
            cleaned = re.split(r"\s+-\s+", normalized)[0].strip()
            return cleaned or title

    return "Sin titulo"


def _is_prensa_image(url):
    if not url:
        return False
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    return (
        parsed.scheme in {"http", "https"}
        and parsed.netloc == "prensa.policiadesalta.gob.ar"
        and "/wp-content/uploads/" in (parsed.path or "")
    )


def _best_src_from_img(img):
    if not img:
        return None

    srcset = (img.get("srcset") or "").strip()
    best_url = None
    best_width = -1

    if srcset:
        for item in srcset.split(","):
            parts = item.strip().split()
            if not parts:
                continue
            candidate = parts[0].strip()
            width = 0
            if len(parts) > 1 and parts[1].endswith("w"):
                try:
                    width = int(parts[1][:-1])
                except ValueError:
                    width = 0
            if candidate and width >= best_width:
                best_url = candidate
                best_width = width

    src = (img.get("src") or "").strip()
    if not best_url and src:
        best_url = src
    return best_url


def _extract_featured_image_url(soup, article):
    if article:
        selectors = [
            "div.entry-content figure.wp-block-image img[src]",
            "div.entry-content img[src]",
            "figure.wp-block-image img[src]",
            "img[src]",
        ]
        for selector in selectors:
            img = article.select_one(selector)
            image_url = _best_src_from_img(img)
            if _is_prensa_image(image_url):
                return image_url

    # Legacy compatibility (old layout).
    style_nodes = soup.find_all("style")
    for style in style_nodes:
        style_text = style.get_text(" ", strip=True)
        if "featured" not in style_text and "background-image" not in style_text:
            continue
        match = re.search(r"url\(['\"]?(https?://[^)'\"]+)['\"]?\)", style_text)
        if match and _is_prensa_image(match.group(1)):
            return match.group(1)

    for meta_key in ("og:image", "twitter:image"):
        for meta in soup.find_all("meta"):
            prop = (meta.get("property") or "").strip().lower()
            name = (meta.get("name") or "").strip().lower()
            if prop != meta_key and name != meta_key:
                continue
            image_url = (meta.get("content") or "").strip()
            if _is_prensa_image(image_url):
                return image_url

    return None


def _extract_paragraphs(article):
    if not article:
        return []

    content = article.select_one("div.entry-content") or article
    candidates = content.find_all("p")
    if not candidates:
        candidates = content.find_all("li")

    parrafos = []
    seen = set()
    for node in candidates:
        text = _clean_text(node.get_text(" ", strip=True))
        if not text or text.startswith("http"):
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        parrafos.append(f"{text}\n")
    return parrafos


def _download_featured_image(image_url, titulo, carpeta_imagenes):
    if not image_url:
        return None, None

    base_name = _sanitize_filename(titulo)
    nombre_original = f"{base_name}_original.jpg"
    nombre_optimizada = f"{base_name}_optimizada.jpg"

    imagen_local = process_image(image_url, nombre_original, carpeta_imagenes)
    imagen_local = crop_height_proportionally(imagen_local)
    if not imagen_local:
        return None, None

    imagen_optimizada = optimize_image(imagen_local, nombre_optimizada, carpeta_imagenes, max_size_kb=50)
    imagen_optimizada = crop_height_proportionally(imagen_optimizada)
    return imagen_local, imagen_optimizada


def parse_noticia_html(html, url, carpeta_imagenes, download_images=True):
    soup = BeautifulSoup(html, "html.parser")
    article = _find_main_article(soup)
    titulo = _extract_title(soup, article)
    imagen_url = _extract_featured_image_url(soup, article)
    parrafos = _extract_paragraphs(article)

    imagen_local = None
    imagen_optimizada = None
    if download_images:
        imagen_local, imagen_optimizada = _download_featured_image(imagen_url, titulo, carpeta_imagenes)

    return {
        "titulo": titulo,
        "url": url,
        "imagen": imagen_local,
        "imagen_optimizada": imagen_optimizada,
        "imagenes_url": imagen_url,
        "parrafos": parrafos,
    }


def scrap_noticia(url, carpeta_imagenes):
    try:
        response = requests.get(url, headers=HEADERS, timeout=15, verify=False, allow_redirects=True)
        response.raise_for_status()
        final_url = response.url or url
        return parse_noticia_html(response.text, final_url, carpeta_imagenes, download_images=True)
    except Exception as exc:
        print(f"[ERROR] {url}: {exc}")
        return {
            "titulo": "",
            "categoria": "",
            "url": url,
            "imagen": None,
            "imagen_optimizada": None,
            "imagenes_url": None,
            "parrafos": [],
        }
