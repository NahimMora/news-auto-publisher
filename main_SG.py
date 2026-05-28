import os
from datetime import datetime

from scraping.saltaGob.links_scraper import scrap_links
from scraping.saltaGob.noticia_scraper import scrap_noticia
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
HISTORICO_PATH = os.path.join(BASE_PATH, "noticias_ejecutadas_sg.json")
SALTAGOB_SCRAPER_ENABLED = (
    os.getenv("SALTAGOB_SCRAPER_ENABLED", "0").strip().lower()
    in {"1", "true", "yes", "on"}
)

if not SALTAGOB_SCRAPER_ENABLED:
    print(
        "[INFO][SG] Scraper de Salta Gobierno desactivado. "
        "Para reactivarlo, definir SALTAGOB_SCRAPER_ENABLED=1."
    )
    raise SystemExit(0)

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


noticias_ejecutadas_sg = load_json(HISTORICO_PATH, default=[])
noticias_ejecutadas_sg = _dedupe_historico(noticias_ejecutadas_sg)
urls_ejecutadas_sg = {
    key for key in (_make_news_key(noticia) for noticia in noticias_ejecutadas_sg) if key
}
blocked_body_keywords = load_blocked_body_keywords()
filtered_keys = build_filtered_news_url_set(load_filtered_news_registry())
known_keys = urls_ejecutadas_sg | filtered_keys
print("[INFO][SG] Obteniendo links de Salta Gobierno...")
links = sorted(scrap_links())
print(f"[INFO][SG] Links encontrados: {len(links)}")

nuevas_noticias_sg = []
links_pendientes = [
    link for link in links if _make_news_key({"url": link}) not in known_keys
]
print(f"[INFO][SG] Links nuevos a procesar: {len(links_pendientes)}")

for i, link in enumerate(links_pendientes, start=1):
    print(f"[INFO][SG] Procesando nota {i}/{len(links_pendientes)}")
    noticia = scrap_noticia(link, FOTOS_PATH)
    news_key = _make_news_key(noticia) or _make_news_key({"url": link})
    if not noticia["titulo"] or not news_key or news_key in known_keys:
        continue

    matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
    if matched_keywords:
        register_filtered_news(
            noticia,
            matched_keywords,
            stage="scrape_sg",
            source="salta_gob",
        )
        filtered_keys.add(news_key)
        known_keys.add(news_key)
        print(
            f"[FILTER][SG] Noticia omitida por keyword en cuerpo: {noticia['titulo']} | "
            f"{', '.join(matched_keywords)}"
        )
        continue

    noticia["canonical_url"] = news_key
    nuevas_noticias_sg.append(noticia)
    noticias_ejecutadas_sg.append(noticia)
    urls_ejecutadas_sg.add(news_key)
    known_keys.add(news_key)

save_json(HISTORICO_PATH, noticias_ejecutadas_sg)

if nuevas_noticias_sg:
    ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
    archivo_nuevas_sg = os.path.join(BASE_PATH, f"nuevas_noticias_sg_{ahora}.json")
    save_json(archivo_nuevas_sg, nuevas_noticias_sg)
    print(f"Guardadas {len(nuevas_noticias_sg)} nuevas noticias.")
else:
    print("No hay nuevas noticias hoy.")
