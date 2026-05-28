from pathlib import Path

from scraping.prensaPolicia.noticia_scraper import parse_noticia_html


def test_parse_noticia_html_new_prensapol_layout():
    html = Path("prensapol_noticia_debug.html").read_text(encoding="utf-8", errors="ignore")

    result = parse_noticia_html(
        html=html,
        url="https://prensa.policiadesalta.gob.ar/?p=5092",
        carpeta_imagenes="data/FotosHs",
        download_images=False,
    )

    assert result["titulo"] == "Demorados por robo en barrio Don Santiago de Capital"
    assert result["url"] == "https://prensa.policiadesalta.gob.ar/?p=5092"
    assert "wp-content/uploads/2026/03/WhatsApp-Image-2026-03-09-at-11.44.34" in result["imagenes_url"]
    assert len(result["parrafos"]) == 5
    assert result["parrafos"][0].startswith("El procedimiento fue esta madrugada")
    assert all("central de polic" not in p.lower() for p in result["parrafos"])
