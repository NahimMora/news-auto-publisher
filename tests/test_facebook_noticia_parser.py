from bs4 import BeautifulSoup

from scraping.prensaPolicia.facebook_noticia_scraper import (
    _dedupe_keep_order,
    _extract_rendered_blocks,
    _extract_images,
    _split_title_and_paragraphs,
)


def test_split_title_and_body_from_description():
    description = (
        "Un hombre demorado y secuestro de una moto en General Guemes\n"
        "Ocurrio esta noche durante un patrullaje preventivo.\n"
        "El sujeto no aporto documentacion."
    )
    titulo, parrafos = _split_title_and_paragraphs("Titulo OG", description)

    assert titulo == "Un hombre demorado y secuestro de una moto en General Guemes"
    assert parrafos == [
        "Ocurrio esta noche durante un patrullaje preventivo.\n",
        "El sujeto no aporto documentacion.\n",
    ]


def test_extract_images_from_meta_tags():
    html = """
    <html>
      <head>
        <meta property="og:image" content="https://img1.example.com/a.jpg" />
        <meta property="og:image" content="https://img2.example.com/b.jpg" />
        <meta property="og:image" content="https://img1.example.com/a.jpg" />
      </head>
    </html>
    """
    soup = BeautifulSoup(html, "html.parser")
    images = _extract_images(soup)
    assert images == ["https://img1.example.com/a.jpg", "https://img2.example.com/b.jpg"]


def test_dedupe_keep_order():
    values = ["uno", "dos", "uno", "tres", "dos", "   ", ""]
    assert _dedupe_keep_order(values) == ["uno", "dos", "tres"]


def test_extract_rendered_blocks_prefers_structured_lines():
    class DummyDriver:
        def execute_script(self, script, primary, fallback):
            return {
                "primary": ["Titulo completo", "Parrafo 1", "Parrafo 2"],
                "fallback": [],
            }

    title, paragraphs = _extract_rendered_blocks(DummyDriver())
    assert title == "Titulo completo"
    assert paragraphs == ["Parrafo 1\n", "Parrafo 2\n"]
