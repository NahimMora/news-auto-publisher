from urllib.parse import urljoin

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from scraping.saltaGob.runtime import LISTING_URL, build_session, load_config, request_with_retries


def _is_valid_saltagob_news_url(url):
    try:
        parsed = urlsplit(str(url or "").strip())
    except Exception:
        return False

    if parsed.scheme not in {"http", "https"}:
        return False
    if parsed.netloc != "www.salta.gob.ar":
        return False

    path = (parsed.path or "").strip("/")
    prefix = "prensa/noticias/"
    if not path.lower().startswith(prefix):
        return False

    slug = path[len(prefix):].strip("/")
    if not slug or "/" in slug:
        return False
    lowered_slug = slug.lower()
    if lowered_slug.startswith(("seccion-", "organismos")):
        return False
    if slug.isdigit():
        return True
    return bool(re.fullmatch(r".+-\d+", slug))


def extract_links_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    if not soup.find("body"):
        raise ValueError("HTML sin <body>")

    deduped = []
    seen = set()
    for anchor in soup.find_all("a", href=True):
        href = (anchor.get("href") or "").strip()
        if not href:
            continue
        full_url = urljoin(LISTING_URL, href)
        lowered = full_url.lower()
        if "/prensa/noticias/" not in lowered and "/prensa/noticia/" not in lowered:
            continue
        if not _is_valid_saltagob_news_url(full_url):
            continue
        if full_url in seen:
            continue
        seen.add(full_url)
        deduped.append(full_url)
    return deduped


def scrap_links_with_status(session=None, config=None):
    config = config or load_config()
    session = session or build_session(config)

    request_result = request_with_retries(
        session,
        LISTING_URL,
        timeout=config.listing_timeout,
        retries=config.listing_retries,
        config=config,
        stage_label="listing",
        allow_redirects=True,
    )

    result = {
        "ok": False,
        "status": request_result["status"],
        "links": [],
        "http_status": request_result.get("http_status"),
        "error": request_result.get("error"),
        "duration_seconds": request_result.get("duration_seconds", 0.0),
        "request_count": request_result.get("request_count", 0),
        "timeouts": request_result.get("timeouts", 0),
        "connection_errors": request_result.get("connection_errors", 0),
        "no_internet_count": request_result.get("no_internet_count", 0),
        "http_403": request_result.get("http_403", 0),
        "http_429": request_result.get("http_429", 0),
        "http_5xx": request_result.get("http_5xx", 0),
        "retry_after_seconds": request_result.get("retry_after_seconds"),
        "retry_after_raw": request_result.get("retry_after_raw"),
    }

    if not request_result.get("ok"):
        return result

    response = request_result.get("response")
    try:
        links = extract_links_from_html(response.text if response else "")
    except Exception as exc:
        result["status"] = "PARSER_ERROR"
        result["error"] = str(exc)
        return result

    result["links"] = links
    result["ok"] = True
    result["status"] = "OK" if links else "OK_EMPTY"
    return result


def scrap_links():
    return scrap_links_with_status().get("links", [])
