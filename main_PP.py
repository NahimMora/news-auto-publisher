import os
from datetime import datetime

from scraping.prensaPolicia.links_scraper import scrap_links_with_status
from scraping.prensaPolicia.noticia_scraper import scrap_noticia
from scraping.prensaPolicia.url_utils import canonicalize_url
from utils.file_manager import load_json, save_json
from utils.news_filters import (
    build_filtered_news_url_set,
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    load_filtered_news_registry,
    register_filtered_news,
)

BASE_PATH = os.path.join(os.getcwd(), "data")
FOTOS_PATH = os.path.join(BASE_PATH, "FotosHs")
HISTORICO_PATH = os.path.join(BASE_PATH, "noticias_ejecutadas_pp.json")

os.makedirs(BASE_PATH, exist_ok=True)
os.makedirs(FOTOS_PATH, exist_ok=True)


def _make_news_key(noticia):
    value = noticia.get("canonical_url") or noticia.get("url") or noticia.get("link")
    if not value:
        return None
    return canonicalize_url(value) or str(value).strip()


def _build_historical_keys(historico):
    keys = set()
    for noticia in historico:
        key = _make_news_key(noticia)
        if key:
            keys.add(key)
    return keys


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


def _scrap_prensa_policial(links):
    noticias = []
    for link in links:
        noticia = scrap_noticia(link, FOTOS_PATH)
        canonical = canonicalize_url(noticia.get("url") or link) or link
        noticia["canonical_url"] = canonical
        noticia["source"] = "prensa_policia"
        noticias.append(noticia)
    return noticias


def main():
    noticias_ejecutadas_pp = load_json(HISTORICO_PATH, default=[])
    noticias_ejecutadas_pp = _dedupe_historico(noticias_ejecutadas_pp)
    historical_keys = _build_historical_keys(noticias_ejecutadas_pp)
    blocked_body_keywords = load_blocked_body_keywords()
    filtered_keys = build_filtered_news_url_set(load_filtered_news_registry())
    known_keys = historical_keys | filtered_keys

    pp_status = scrap_links_with_status()
    if not pp_status.get("ok"):
        motivo = pp_status.get("error_type") or "error_desconocido"
        print(f"[WARN] PrensaPolicia no disponible ({motivo}). No se procesaran noticias.")
        noticias_scrapeadas = []
    elif not pp_status.get("links"):
        print("[WARN] PrensaPolicia respondio OK, pero no se detectaron links en portada.")
        noticias_scrapeadas = []
    else:
        print(f"[INFO] PrensaPolicia disponible. Links detectados: {len(pp_status['links'])}")
        noticias_scrapeadas = _scrap_prensa_policial(pp_status["links"])

    nuevas_noticias_pp = []
    for noticia in noticias_scrapeadas:
        key = _make_news_key(noticia)
        titulo = (noticia.get("titulo") or "").strip()
        if not key or not titulo:
            continue
        if key in known_keys:
            continue

        matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
        if matched_keywords:
            register_filtered_news(
                noticia,
                matched_keywords,
                stage="scrape_pp",
                source="prensa_policia",
            )
            filtered_keys.add(key)
            known_keys.add(key)
            print(
                f"[FILTER][PP] Noticia omitida por keyword en cuerpo: {titulo} | "
                f"{', '.join(matched_keywords)}"
            )
            continue

        nuevas_noticias_pp.append(noticia)
        noticias_ejecutadas_pp.append(noticia)
        historical_keys.add(key)
        known_keys.add(key)

    save_json(HISTORICO_PATH, noticias_ejecutadas_pp)

    if nuevas_noticias_pp:
        _ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
        archivo_nuevas_pp = os.path.join(BASE_PATH, "noticias_norewrite_pp.json")
        save_json(archivo_nuevas_pp, nuevas_noticias_pp)
        print(f"Guardadas {len(nuevas_noticias_pp)} nuevas noticias.")
    else:
        print("No hay nuevas noticias hoy.")


if __name__ == "__main__":
    main()
