import re
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "gbraid",
    "wbraid",
    "mc_cid",
    "mc_eid",
}


def normalize_text_for_key(value):
    return " ".join(str(value or "").strip().lower().split())


def canonicalize_url_for_key(value):
    raw = str(value or "").strip()
    if not raw:
        return ""

    if raw.startswith("www."):
        raw = f"https://{raw}"

    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.netloc:
        return normalize_text_for_key(raw).rstrip("/")

    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = re.sub(r"/+", "/", parsed.path or "").rstrip("/")
    query_pairs = _strip_tracking_query(parsed.query)
    query = urlencode(query_pairs, doseq=True)

    if netloc.endswith("salta.gob.ar") and "/prensa/noticias/" in path.lower():
        match = re.search(r"-(\d+)$", path)
        if match:
            return f"{scheme}://{netloc}/prensa/noticias/{match.group(1)}"
        match = re.fullmatch(r"/prensa/noticias/(\d+)", path, flags=re.IGNORECASE)
        if match:
            return f"{scheme}://{netloc}/prensa/noticias/{match.group(1)}"

    if netloc == "prensa.policiadesalta.gob.ar":
        params = parse_qs(query, keep_blank_values=False)
        post_id = (params.get("p") or [""])[0].strip()
        if post_id:
            return f"{scheme}://{netloc}/?p={post_id}"

    if netloc == "prensa.municipalidadsalta.gob.ar":
        return urlunsplit((scheme, netloc, path, "", "")).rstrip("/")

    return urlunsplit((scheme, netloc, path, query, "")).rstrip("/")


def _strip_tracking_query(query):
    if not query:
        return []

    pairs = []
    for key, value in parse_qsl(query, keep_blank_values=True):
        normalized_key = key.lower()
        if normalized_key in TRACKING_QUERY_KEYS:
            continue
        if any(normalized_key.startswith(prefix) for prefix in TRACKING_QUERY_PREFIXES):
            continue
        pairs.append((key, value))
    return pairs
