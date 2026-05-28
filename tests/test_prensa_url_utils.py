from scraping.prensaPolicia.url_utils import (
    canonicalize_url,
    extract_urls_from_text,
    is_facebook_url,
    unwrap_facebook_redirect,
)


def test_unwrap_facebook_redirect():
    wrapped = "https://l.facebook.com/l.php?u=https%3A%2F%2Fwww.facebook.com%2Fshare%2Fp%2F1CXd1mYEtY%2F&h=abc"
    unwrapped = unwrap_facebook_redirect(wrapped)
    assert unwrapped == "https://www.facebook.com/share/p/1CXd1mYEtY/"


def test_canonicalize_facebook_url_normalizes_host_and_query():
    raw = "https://m.facebook.com/story.php?story_fbid=123&id=456&utm_source=foo"
    canonical = canonicalize_url(raw)
    assert canonical == "https://www.facebook.com/story.php?id=456&story_fbid=123"


def test_canonicalize_share_url_keeps_trailing_slash():
    raw = "https://www.facebook.com/share/p/1CXd1mYEtY"
    canonical = canonicalize_url(raw)
    assert canonical == "https://www.facebook.com/share/p/1CXd1mYEtY/"


def test_extract_urls_from_text_and_filter():
    text = (
        "Link 1 https://www.facebook.com/share/p/1CXd1mYEtY/ "
        "y link 2 https://example.com/nota"
    )
    urls = extract_urls_from_text(text)
    assert len(urls) == 2
    assert is_facebook_url(urls[0]) is True
    assert is_facebook_url(urls[1]) is False
