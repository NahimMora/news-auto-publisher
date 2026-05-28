from bs4 import BeautifulSoup
import requests
from urllib.parse import urljoin

urlBase = 'https://prensa.municipalidadsalta.gob.ar'
urlScrap = 'https://prensa.municipalidadsalta.gob.ar/archivo-noticias/'

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36'
}

def get_list_links():
    response = requests.get(urlScrap, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    links = soup.find_all('a', href=True)

    noticia_links = set()
    for link in links:
        href = link['href']
        full_url = urljoin(urlBase, href)
        # Filtrar solo noticias individuales
        if (full_url.startswith('https://prensa.municipalidadsalta.gob.ar/') and
            full_url.count('/') > 3 and
            'archivo-noticias' not in full_url):
            noticia_links.add(full_url)
            
    return noticia_links

def scrap_links():
    urls = get_list_links()
    return urls
