from scraping.prensaPolicia.wpp_links_scraper import _extract_facebook_links


def test_extract_facebook_links_without_duplicates():
    messages = [
        {
            "text": "Mira esto https://www.facebook.com/share/p/1CXd1mYEtY/",
            "links": [],
            "is_outgoing": False,
        },
        {
            "text": "Link repetido",
            "links": ["https://m.facebook.com/share/p/1CXd1mYEtY/?utm_source=x"],
            "is_outgoing": False,
        },
        {
            "text": "Otro dominio https://example.com/noticia",
            "links": [],
            "is_outgoing": False,
        },
    ]

    links = _extract_facebook_links(messages)
    assert links == ["https://www.facebook.com/share/p/1CXd1mYEtY/"]
