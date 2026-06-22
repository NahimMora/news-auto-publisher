from scraping.saltaGob.noticia_scraper import parse_noticia_html


def test_parse_noticia_html_keeps_only_main_image_and_content():
    html = """
    <html>
      <body>
        <h1 class="h2 mt-0 font-weight-bold">Titulo principal</h1>
        <p class="lead">Bajada destacada</p>
        <a data-fancybox="group" href="/media/principal.jpg">Imagen principal</a>
        <div class="contenido">
          <p>Primer parrafo.</p>
          <p class="small">Fuente: no debe quedar</p>
          <ul>
            <li>Item uno</li>
            <li>Item dos</li>
          </ul>
          <img src="/media/secundaria.jpg" />
        </div>
      </body>
    </html>
    """

    result = parse_noticia_html(
        html,
        "https://www.salta.gob.ar/prensa/noticias/titulo-principal-108122",
    )

    assert result["titulo"] == "Titulo principal"
    assert result["imagenes_url"] == ["https://www.salta.gob.ar/media/principal.jpg"]
    assert result["imagenes_secundarias"] == []
    assert result["parrafos"][0] == "Bajada destacada"
    assert result["parrafos"][1] == "Primer parrafo."
    assert result["parrafos"][2] == {
        "tipo": "lista",
        "estilo": "desordenada",
        "items": ["Item uno", "Item dos"],
    }
