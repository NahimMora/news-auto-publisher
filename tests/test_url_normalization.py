from utils.url_normalization import canonicalize_url_for_key


def test_canonicalize_salta_gob_news_uses_numeric_id():
    first = "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-vicitmas-de-violencias-107360"
    second = "https://www.salta.gob.ar/prensa/noticias/optimizan-los-circuitos-de-asistencia-a-las-victimas-de-violencias-107360"

    assert canonicalize_url_for_key(first) == canonicalize_url_for_key(second)
    assert canonicalize_url_for_key(first) == "https://www.salta.gob.ar/prensa/noticias/107360"


def test_canonicalize_salta_gob_non_article_pages_are_not_collapsed_to_fake_ids():
    assert (
        canonicalize_url_for_key("https://www.salta.gob.ar/prensa/noticias/organismos")
        == "https://www.salta.gob.ar/prensa/noticias/organismos"
    )
    assert (
        canonicalize_url_for_key("https://www.salta.gob.ar/prensa/noticias/seccion-informes-especiales-8")
        == "https://www.salta.gob.ar/prensa/noticias/seccion-informes-especiales-8"
    )
    assert (
        canonicalize_url_for_key("https://www.salta.gob.ar/prensa/noticias/organismos/gobernacion-1")
        == "https://www.salta.gob.ar/prensa/noticias/organismos/gobernacion-1"
    )


def test_canonicalize_prensa_policia_keeps_post_id_only():
    raw = "https://prensa.policiadesalta.gob.ar/?p=7757&utm_source=foo"

    assert canonicalize_url_for_key(raw) == "https://prensa.policiadesalta.gob.ar/?p=7757"


def test_canonicalize_municipalidad_ignores_tracking_query_and_trailing_slash():
    first = "https://prensa.municipalidadsalta.gob.ar/nota-importante/?utm_source=facebook"
    second = "https://prensa.municipalidadsalta.gob.ar/nota-importante"

    assert canonicalize_url_for_key(first) == canonicalize_url_for_key(second)
    assert canonicalize_url_for_key(first) == "https://prensa.municipalidadsalta.gob.ar/nota-importante"


def test_canonicalize_generic_url_drops_tracking_but_keeps_real_query():
    raw = "https://example.com/nota/?id=123&utm_campaign=test&fbclid=abc"

    assert canonicalize_url_for_key(raw) == "https://example.com/nota?id=123"
