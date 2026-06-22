from scraping.saltaGob.links_scraper import extract_links_from_html


def test_extract_links_from_html_filters_and_dedupes_saltagob_links():
    html = """
    <html>
      <body>
        <a href="/prensa/noticias/primera-nota-108122">Primera</a>
        <a href="https://www.salta.gob.ar/prensa/noticias/segunda-nota-108123">Segunda</a>
        <a href="/prensa/noticias/primera-nota-108122">Duplicada</a>
        <a href="/prensa/seccion/salud">Seccion</a>
        <a href="/prensa/organismo/salud">Organismo</a>
        <a href="/prensa/noticias/organismo-especial-108124">Slug valido</a>
        <a href="/prensa/noticias/organismos">Organismos invalido</a>
        <a href="/prensa/noticias/seccion-informes-especiales-8">Seccion invalida</a>
        <a href="/prensa/noticias/organismos/gobernacion-1">Organismo nested invalido</a>
        <a href="/algo/noticia-invalida">No valida</a>
      </body>
    </html>
    """

    links = extract_links_from_html(html)

    assert links == [
        "https://www.salta.gob.ar/prensa/noticias/primera-nota-108122",
        "https://www.salta.gob.ar/prensa/noticias/segunda-nota-108123",
        "https://www.salta.gob.ar/prensa/noticias/organismo-especial-108124",
    ]
