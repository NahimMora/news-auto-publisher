import re
from urllib.parse import parse_qsl, parse_qs, unquote, urlencode, urlparse, urlunparse


FACEBOOK_DOMAINS = {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "l.facebook.com",
    "lm.facebook.com",
    "fb.watch",
    "www.fb.watch",
}


def _strip_port(host):
    return host.split(":", 1)[0].strip().lower()


def is_facebook_url(url):
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return False

    host = _strip_port(parsed.netloc)
    if not host:
        return False
    return host in FACEBOOK_DOMAINS or host.endswith(".facebook.com")


def unwrap_facebook_redirect(url):
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return url

    host = _strip_port(parsed.netloc)
    if host not in {"l.facebook.com", "lm.facebook.com"}:
        return url

    query = parse_qs(parsed.query)
    target = query.get("u", [None])[0]
    if not target:
        return url
    return unquote(target)


def canonicalize_url(url):
    if not url:
        return None

    value = str(url).strip()
    if not value:
        return None

    if value.startswith("www."):
        value = f"https://{value}"

    value = unwrap_facebook_redirect(value)

    try:
        parsed = urlparse(value)
    except Exception:
        return None

    if not parsed.scheme or not parsed.netloc:
        return None

    host = _strip_port(parsed.netloc)
    if host == "m.facebook.com":
        host = "www.facebook.com"

    raw_path = re.sub(r"/+", "/", parsed.path or "/")
    keep_trailing_slash = False
    if is_facebook_url(value):
        share_prefixes = ("/share/p/", "/share/r/", "/share/v/")
        keep_trailing_slash = raw_path.lower().startswith(share_prefixes)

    path = raw_path.rstrip("/")
    if not path:
        path = "/"
    if keep_trailing_slash and not path.endswith("/"):
        path = f"{path}/"

    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    if is_facebook_url(value):
        keep_keys = {
            "story_fbid",
            "id",
            "fbid",
            "set",
            "comment_id",
            "reply_comment_id",
        }
        query_pairs = [(k, v) for k, v in query_pairs if k in keep_keys]

    query = urlencode(sorted(query_pairs), doseq=True)
    return urlunparse(("https", host, path, "", query, ""))


def extract_urls_from_text(text):
    if not text:
        return []
    return re.findall(r"https?://[^\s<>\"]+", str(text))
