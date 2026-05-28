from pathlib import Path

from scraping.prensaPolicia.links_scraper import extract_links_from_html


def test_extract_links_from_new_prensapol_layout():
    html = Path("prensapol_debug.html").read_text(encoding="utf-8", errors="ignore")
    links = extract_links_from_html(html)

    assert len(links) == 8
    assert links[0] == "https://prensa.policiadesalta.gob.ar/?p=5103"
    assert links[1] == "https://prensa.policiadesalta.gob.ar/?p=5104"
    assert "https://prensa.policiadesalta.gob.ar/?p=2651" not in links
    assert len(links) == len(set(links))
