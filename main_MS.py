import os
from datetime import datetime

from scraping.municipalidadSalta.links_scraper import scrap_links
from scraping.municipalidadSalta.noticia_scraper import scrap_noticia
from utils.file_manager import load_json, save_json
from utils.news_filters import (
    build_filtered_news_url_set,
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    load_filtered_news_registry,
    register_filtered_news,
)
from utils.url_normalization import canonicalize_url_for_key

BASE_PATH = os.path.join(os.getcwd(), "data")
FOTOS_PATH = os.path.join(BASE_PATH, "FotosHs")
HISTORICO_PATH = os.path.join(BASE_PATH, "noticias_ejecutadas_ms.json")

os.makedirs(BASE_PATH, exist_ok=True)
os.makedirs(FOTOS_PATH, exist_ok=True)


def _make_news_key(noticia):
    for field in ("canonical_url", "url", "link"):
        value = canonicalize_url_for_key(noticia.get(field))
        if value:
            return value
    return None


def _dedupe_historico(historico):
    keys = set()
    deduped = []
    for noticia in historico:
        key = _make_news_key(noticia)
        if key and key in keys:
            continue
        if key:
            keys.add(key)
        deduped.append(noticia)
    return deduped


noticias_ejecutadas_ms = load_json(HISTORICO_PATH, default=[])
noticias_ejecutadas_ms = _dedupe_historico(noticias_ejecutadas_ms)
historical_keys = {
    key for key in (_make_news_key(noticia) for noticia in noticias_ejecutadas_ms) if key
}
blocked_body_keywords = load_blocked_body_keywords()
filtered_keys = build_filtered_news_url_set(load_filtered_news_registry())
known_keys = historical_keys | filtered_keys
links = sorted(scrap_links())

nuevas_noticias_ms = []
links_pendientes = [
    link for link in links if _make_news_key({"url": link}) not in known_keys
]

for link in links_pendientes:
    noticia = scrap_noticia(link, FOTOS_PATH)
    news_key = _make_news_key(noticia) or _make_news_key({"url": link})
    if not noticia["titulo"] or not news_key or news_key in known_keys:
        continue

    matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
    if matched_keywords:
        register_filtered_news(
            noticia,
            matched_keywords,
            stage="scrape_ms",
            source="municipalidad_salta",
        )
        filtered_keys.add(news_key)
        known_keys.add(news_key)
        print(
            f"[FILTER][MS] Noticia omitida por keyword en cuerpo: {noticia['titulo']} | "
            f"{', '.join(matched_keywords)}"
        )
        continue

    noticia["canonical_url"] = news_key
    nuevas_noticias_ms.append(noticia)
    noticias_ejecutadas_ms.append(noticia)
    historical_keys.add(news_key)
    known_keys.add(news_key)

save_json(HISTORICO_PATH, noticias_ejecutadas_ms)

if nuevas_noticias_ms:
    ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
    archivo_nuevas_ms = os.path.join(BASE_PATH, f"nuevas_noticias_ms_{ahora}.json")
    save_json(archivo_nuevas_ms, nuevas_noticias_ms)
    print(f"Guardadas {len(nuevas_noticias_ms)} nuevas noticias.")
else:
    print("No hay nuevas noticias hoy.")
