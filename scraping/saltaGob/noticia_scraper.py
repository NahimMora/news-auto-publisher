import os
import re
import requests
from bs4 import BeautifulSoup
from utils.image_processor import process_image, optimize_image

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36'
}
MAX_NEWS_IMAGES = 3

def extraer_texto_limpio(element):
    """
    Extrae el texto de un elemento preservando los espacios correctamente.
    Agrega espacios entre elementos inline para evitar palabras pegadas.
    """
    if not element:
        return ""
    
    # Obtener el texto con separador de espacio
    texto = element.get_text(separator=" ", strip=True)
    
    # Normalizar espacios múltiples
    texto = re.sub(r'\s+', ' ', texto)
    
    return texto.strip()

def scrap_noticia(url, carpeta_imagenes):
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        
        # --- Título ---
        titulo_tag = soup.find('h1', class_='h2 mt-0 font-weight-bold')
        titulo = extraer_texto_limpio(titulo_tag) if titulo_tag else "Sin título"
        
        # --- Subtítulo ---
        subtitulo_tag = soup.find('p', class_='lead')
        subtitulo = extraer_texto_limpio(subtitulo_tag) if subtitulo_tag else None
        
        # --- Párrafos y listas ---
        parrafos = []
        if subtitulo:
            parrafos.append(subtitulo)
        
        contenido_div = soup.find('div', class_='contenido')
        if contenido_div:
            # 🔹 Obtener TODOS los párrafos y listas dentro del contenido
            for element in contenido_div.find_all(['p', 'ul', 'ol']):
                if element.name == 'p':
                    # 🔹 Filtrar párrafos no deseados
                    # Excluir si tiene clases específicas o si está dentro de ciertos contenedores
                    if element.get('class'):
                        clases = ' '.join(element.get('class'))
                        # Excluir párrafos con clases como "small", "texto-blanco2", etc.
                        if any(cls in clases for cls in ['small', 'texto-blanco', 'color-rojo', 'font-italic']):
                            continue
                    
                    texto = extraer_texto_limpio(element)
                    
                    # 🔹 Excluir párrafos que solo contengan información de fuente
                    if texto and not texto.startswith('Fuente:'):
                        parrafos.append(texto)
                
                elif element.name in ['ul', 'ol']:
                    # Extraer todos los items de la lista
                    items = []
                    for li in element.find_all('li'):
                        texto_li = extraer_texto_limpio(li)
                        if texto_li:
                            items.append(texto_li)
                    
                    if items:
                        # Agregar la lista como un diccionario
                        parrafos.append({
                            'tipo': 'lista',
                            'estilo': 'ordenada' if element.name == 'ol' else 'desordenada',
                            'items': items
                        })
        
        # --- Imagen principal ---
        imagen_tag = soup.find("a", attrs={"data-fancybox": "group"})
        imagen_url = imagen_tag["href"] if imagen_tag else None
        imagen_local = None
        imagen_optimizada = None
        
        imagenes_url = []
        
        if imagen_url:
            imagenes_url.append(imagen_url)
            base_name = re.sub(r'[^a-zA-Z0-9_-]', '', titulo[:50].replace(' ', '_'))
            nombre_original = f"{base_name}_original.jpg"
            nombre_optimizada = f"{base_name}_optimizada.jpg"
            
            # 🔹 Descarga la imagen y la reescala (sin optimizar)
            imagen_local = process_image(
                imagen_url, 
                nombre_original, 
                carpeta_imagenes
            )
            
            # 🔹 Genera la versión optimizada (más liviana)
            if imagen_local:
                imagen_optimizada = optimize_image(
                    imagen_local, 
                    nombre_optimizada, 
                    carpeta_imagenes, 
                    max_size_kb=50
                )
        
        imagenes_secundarias = []
        
        # Buscar galería para excluirla
        galeria = soup.find("ul", class_="list-unstyled row my-3")
        imagenes_galeria = set()
        if galeria:
            for a_tag in galeria.find_all("a", href=True):
                imagenes_galeria.add(a_tag["href"])
        
        # Buscar imágenes dentro del contenido (excepto galería)
        if contenido_div:
            for img_tag in contenido_div.find_all("img", src=True):
                if len(imagenes_url) >= MAX_NEWS_IMAGES:
                    break
                src = img_tag["src"]
                # Evitar duplicados o imágenes de la galería
                if src not in imagenes_galeria and src != imagen_url:
                    imagenes_url.append(src)                    
                    try:
                        nombre_img = f"{re.sub(r'[^a-zA-Z0-9_-]', '', titulo[:50])}_sec_{len(imagenes_secundarias)+1}.jpg"
                        ruta_img = os.path.join(carpeta_imagenes, nombre_img)
                        resp_img = requests.get(src, headers=headers, timeout=10)
                        resp_img.raise_for_status()
                        with open(ruta_img, "wb") as f:
                            f.write(resp_img.content)
                        imagenes_secundarias.append(ruta_img)
                    except Exception as e:
                        print(f"[WARN] No se pudo descargar imagen secundaria: {e}")
        
        return {
            "titulo": titulo,
            "url": url,
            "imagen": imagen_local,
            "imagen_optimizada": imagen_optimizada,
            "imagenes_secundarias": imagenes_secundarias,
            "imagenes_url": imagenes_url,
            "parrafos": parrafos,
        }
        
    except Exception as e:
        print(f"[ERROR] {url}: {e}")
        return {
            "titulo": "",
            "url": url,
            "imagen": None,
            "imagen_optimizada": None,
            "imagenes_secundarias": [],
            "imagenes_url": [],
            "parrafos": []
        }
