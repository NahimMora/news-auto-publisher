from bs4 import BeautifulSoup
import requests
from urllib.parse import urljoin

urlBase = 'https://www.salta.gob.ar/prensa'

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36'
}

REQUEST_TIMEOUT = 15
REQUEST_RETRIES = 2

def get_list_links():
    last_error = None
    response = None

    for intento in range(1, REQUEST_RETRIES + 1):
        try:
            response = requests.get(urlBase, headers=headers, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            break
        except requests.RequestException as exc:
            last_error = exc
            print(f"[WARN][SG] Intento {intento}/{REQUEST_RETRIES} fallido al acceder a {urlBase}: {exc}")

    if response is None:
        print(f"[ERROR][SG] No se pudo obtener listado de noticias en {urlBase}: {last_error}")
        return set()

    soup = BeautifulSoup(response.text, 'html.parser')

    links = soup.find_all('a', href=True)

    noticia_links = set()
    for link in links:
        href = link['href']
        if href.startswith("/prensa/noticias/") or "/noticia" in href.lower():
            full_url = urljoin(urlBase, href)
            noticia_links.add(full_url)
    return noticia_links

def filtrar_noticias(urls):
    filtradas = set()
    for url in urls:
        if "seccion" not in url.lower() and "organismo" not in url.lower():
            filtradas.add(url)
    return filtradas

def scrap_links():
    urls = get_list_links()
    urls_filtradas = filtrar_noticias(urls)
    return urls_filtradas
