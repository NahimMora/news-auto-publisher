import re
import urllib3
import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

from utils.image_processor import optimize_image, process_image
from .crop_proportionally import crop_height_proportionally
from .url_utils import canonicalize_url

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
}

_BLOCK_SELECTOR = 'span[dir="auto"] div[style*="text-align: start"]'
_ARTICLE_TEXT_SELECTOR = 'div[role="article"] div[dir="auto"]'
_ARTICLE_IMG_SELECTOR = 'div[role="article"] img[src]'


def _sanitize_title_for_file(title):
    base = re.sub(r"[^a-zA-Z0-9_-]", "", (title or "facebook_post")[:60].replace(" ", "_"))
    return base or "facebook_post"


def _extract_meta_values(soup, key):
    values = []
    for meta in soup.find_all("meta"):
        prop = (meta.get("property") or "").strip().lower()
        name = (meta.get("name") or "").strip().lower()
        if prop == key.lower() or name == key.lower():
            content = (meta.get("content") or "").strip()
            if content:
                values.append(content)
    return values


def _clean_text(value):
    if not value:
        return ""
    text = str(value).replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _clean_title(value):
    title = _clean_text(value)
    title = re.sub(r"\s*\|\s*Facebook\s*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s*-\s*Facebook\s*$", "", title, flags=re.IGNORECASE)
    return title.strip() or "Sin titulo"


def _split_title_and_paragraphs(og_title, og_description):
    description = _clean_text(og_description)
    lines = [line.strip(" \t-*") for line in description.split("\n") if line.strip()]

    if lines:
        titulo = lines[0]
        parrafos = lines[1:]
    else:
        titulo = _clean_title(og_title)
        parrafos = []

    if not titulo:
        titulo = _clean_title(og_title)
    if not titulo:
        titulo = "Sin titulo"

    if not parrafos and description:
        parrafos = [description]

    parrafos = [f"{p}\n" for p in parrafos if p]
    return titulo, parrafos


def _extract_images_from_meta(soup):
    images = []
    for img_url in _extract_meta_values(soup, "og:image"):
        if img_url and img_url not in images:
            images.append(img_url)
    return images


def _extract_images(soup):
    return _extract_images_from_meta(soup)


def _download_images(image_urls, titulo, carpeta_imagenes):
    if not image_urls:
        return None, None, []

    base_name = _sanitize_title_for_file(titulo)
    main_image = None
    main_optimized = None
    secondary_images = []

    for idx, img_url in enumerate(image_urls):
        if idx == 0:
            nombre_original = f"{base_name}_original.jpg"
            nombre_optimizada = f"{base_name}_optimizada.jpg"
            local = process_image(img_url, nombre_original, carpeta_imagenes)
            local = crop_height_proportionally(local)
            if local:
                main_image = local
                main_optimized = optimize_image(local, nombre_optimizada, carpeta_imagenes, max_size_kb=70)
                main_optimized = crop_height_proportionally(main_optimized)
            continue

        nombre_sec = f"{base_name}_sec_{idx}.jpg"
        local_sec = process_image(img_url, nombre_sec, carpeta_imagenes)
        local_sec = crop_height_proportionally(local_sec)
        if local_sec:
            secondary_images.append(local_sec)

    return main_image, main_optimized, secondary_images


def _dedupe_keep_order(values):
    seen = set()
    out = []
    for value in values:
        key = value.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def _extract_rendered_blocks(driver):
    data = driver.execute_script(
        """
        const primary = Array.from(document.querySelectorAll(arguments[0]))
            .map((n) => (n.innerText || '').trim())
            .filter(Boolean);
        const fallback = Array.from(document.querySelectorAll(arguments[1]))
            .map((n) => (n.innerText || '').trim())
            .filter(Boolean);
        return { primary, fallback };
        """,
        _BLOCK_SELECTOR,
        _ARTICLE_TEXT_SELECTOR,
    ) or {}
    primary = [_clean_text(text) for text in (data.get("primary") or []) if _clean_text(text)]
    fallback = [_clean_text(text) for text in (data.get("fallback") or []) if _clean_text(text)]
    primary = _dedupe_keep_order(primary)
    fallback = _dedupe_keep_order(fallback)

    if len(primary) >= 2:
        texts = primary
    elif len(fallback) >= 2:
        texts = fallback
    else:
        texts = primary or fallback

    if not texts:
        return None, []

    # Si el primer bloque tiene saltos de linea, puede contener todo el post completo.
    first = texts[0]
    if "\n" in first:
        lines = [x.strip() for x in first.split("\n") if x.strip()]
        lines = _dedupe_keep_order(lines)
    else:
        lines = texts

    if not lines:
        return None, []

    # Caso raro: bloque unico muy largo sin cortes claros.
    if len(lines) == 1 and len(lines[0]) > 180:
        blob = re.sub(r"(?<=[a-záéíóúñ])(?=[A-ZÁÉÍÓÚÑ])", " ", lines[0])
        maybe_sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", blob) if x.strip()]
        if len(maybe_sentences) >= 2:
            lines = [maybe_sentences[0]] + maybe_sentences[1:]

    titulo = lines[0]
    parrafos = [f"{line}\n" for line in lines[1:]]
    return titulo, parrafos


def _extract_rendered_images(driver):
    urls = driver.execute_script(
        """
        const imgs = Array.from(document.querySelectorAll(arguments[0]));
        return imgs.map((img) => (img.getAttribute('src') || '').trim()).filter(Boolean);
        """,
        _ARTICLE_IMG_SELECTOR,
    ) or []
    out = []
    for src in urls:
        if "scontent" not in src and "fbcdn.net" not in src:
            continue
        if src not in out:
            out.append(src)
    return out


def _build_facebook_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-notifications")
    options.add_argument("--lang=es")
    options.add_argument("--user-agent=Mozilla/5.0")

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(45)
    return driver


class FacebookRenderedClient:
    def __init__(self):
        self.driver = _build_facebook_driver()

    def close(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def extract(self, url, timeout=20):
        if not self.driver:
            return None

        try:
            self.driver.get(url)
            WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, _ARTICLE_TEXT_SELECTOR))
            )
        except Exception:
            return None

        title, paragraphs = _extract_rendered_blocks(self.driver)
        images = _extract_rendered_images(self.driver)

        if not title:
            return None
        return {
            "titulo": title,
            "parrafos": paragraphs,
            "imagenes_url": images,
            "final_url": canonicalize_url(self.driver.current_url) or canonicalize_url(url) or url,
        }


def scrap_noticia_facebook(url, carpeta_imagenes, timeout=15, rendered_client=None):
    original_url = str(url).strip()
    canonical_input = canonicalize_url(original_url)

    # Fallback base (meta tags), util si Selenium falla.
    og_title = ""
    og_description = ""
    image_urls = []
    final_url = canonical_input or original_url

    try:
        resp = requests.get(
            original_url,
            headers=HEADERS,
            timeout=timeout,
            verify=False,
            allow_redirects=True,
        )
        if resp.status_code >= 500:
            resp.raise_for_status()
        final_url = canonicalize_url(resp.url) or final_url
        soup = BeautifulSoup(resp.text, "html.parser")

        og_title = (_extract_meta_values(soup, "og:title") or [""])[0]
        og_description = (_extract_meta_values(soup, "og:description") or [""])[0]
        image_urls = _extract_images_from_meta(soup)
    except Exception as exc:
        print(f"[WARN] Fallback HTML no disponible ({original_url}): {exc}")

    titulo, parrafos = _split_title_and_paragraphs(og_title, og_description)

    # Intento principal: DOM renderizado para obtener texto completo.
    if rendered_client:
        rendered = rendered_client.extract(original_url)
        if rendered:
            rendered_title = _clean_text(rendered.get("titulo"))
            rendered_pars = rendered.get("parrafos") or []

            if rendered_pars:
                parrafos = rendered_pars
            elif rendered_title and len(rendered_title) > 140:
                parrafos = [f"{rendered_title}\n"]

            if rendered_title and len(rendered_title) <= 140:
                titulo = rendered_title

            if rendered.get("imagenes_url"):
                image_urls = rendered["imagenes_url"]
            if rendered.get("final_url"):
                final_url = rendered["final_url"]

    imagen_local, imagen_optimizada, imagenes_secundarias = _download_images(image_urls, titulo, carpeta_imagenes)

    return {
        "titulo": titulo,
        "url": final_url,
        "canonical_url": final_url,
        "source_url": original_url,
        "source": "facebook_wpp",
        "imagen": imagen_local,
        "imagen_optimizada": imagen_optimizada,
        "imagenes_url": image_urls,
        "imagenes_secundarias": imagenes_secundarias,
        "parrafos": parrafos,
    }
