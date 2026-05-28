from urllib.parse import parse_qs, urlparse

import requests
import urllib3
from bs4 import BeautifulSoup
from requests.exceptions import ReadTimeout, RequestException

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

URL_BASE = "https://prensa.policiadesalta.gob.ar/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36"
    )
}
MAX_LINKS = 8


def _is_valid_post_url(url):
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return False

    if parsed.scheme not in {"http", "https"}:
        return False
    if parsed.netloc != "prensa.policiadesalta.gob.ar":
        return False

    query = parse_qs(parsed.query or "")
    if "page_id" in query or "feed" in query:
        return False

    post_id = (query.get("p") or [None])[0]
    if post_id and str(post_id).isdigit():
        return True

    # Compatibilidad por si cambian a enlaces "pretty permalinks".
    path = (parsed.path or "").strip("/")
    if not path:
        return False
    if path.startswith(("wp-content/", "wp-admin/", "wp-includes/")):
        return False
    if "." in path.split("/")[-1]:
        return False
    return True


def _dedupe_links(links):
    seen = set()
    deduped = []
    for link in links:
        value = str(link or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped


def _extract_links_new_layout(soup):
    links = []
    for article in soup.select("article.entry-card"):
        anchor = article.select_one("h2.entry-title a[href]") or article.select_one("a[rel~=bookmark][href]")
        if not anchor:
            continue
        href = (anchor.get("href") or "").strip()
        if _is_valid_post_url(href):
            links.append(href)
    return _dedupe_links(links)


def _extract_links_legacy_layout(soup):
    links = []
    for modulo in soup.find_all("div", class_="td_module_flex", limit=20):
        titulo = modulo.find("h3", class_="entry-title")
        if titulo and titulo.find("a", href=True):
            href = (titulo.find("a").get("href") or "").strip()
            if _is_valid_post_url(href):
                links.append(href)
    return _dedupe_links(links)


def extract_links_from_html(html):
    soup = BeautifulSoup(html, "html.parser")

    # Estructura actual (Blocksy)
    links = _extract_links_new_layout(soup)
    if links:
        return links[:MAX_LINKS]

    # Estructura anterior (td_module_flex)
    links = _extract_links_legacy_layout(soup)
    if links:
        return links[:MAX_LINKS]

    # Fallback general en caso de cambios menores.
    fallback = []
    for anchor in soup.select("main.site-main a[href]"):
        href = (anchor.get("href") or "").strip()
        if _is_valid_post_url(href):
            fallback.append(href)
    return _dedupe_links(fallback)[:MAX_LINKS]


def get_list_links_with_status():
    """Obtiene links desde PP y retorna estado de conectividad."""
    status = {
        "ok": False,
        "links": [],
        "error": None,
        "error_type": None,
        "status_code": None,
    }

    try:
        response = requests.get(URL_BASE, headers=HEADERS, timeout=15, verify=False)
        status["status_code"] = response.status_code
        response.raise_for_status()
        links = extract_links_from_html(response.text)
    except ReadTimeout as exc:
        status["error"] = str(exc)
        status["error_type"] = "timeout"
        print(f"[WARN] No se pudo acceder a {URL_BASE}: {exc}")
        return status
    except RequestException as exc:
        status["error"] = str(exc)
        status["error_type"] = "request_error"
        print(f"[WARN] No se pudo acceder a {URL_BASE}: {exc}")
        return status
    except Exception as exc:
        status["error"] = str(exc)
        status["error_type"] = "unexpected_error"
        print(f"[WARN] No se pudo acceder a {URL_BASE}: {exc}")
        return status

    status["links"] = links
    status["ok"] = True
    return status


def get_list_links():
    return get_list_links_with_status()["links"]


def scrap_links_with_status():
    return get_list_links_with_status()


def scrap_links():
    return scrap_links_with_status()["links"]


if __name__ == "__main__":
    scrap_links()
