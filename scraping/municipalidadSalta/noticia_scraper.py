import os
import re
import requests
from bs4 import BeautifulSoup
from utils.image_processor import process_image, optimize_image

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36'
}
MAX_NEWS_IMAGES = 3

def scrap_noticia(url, carpeta_imagenes):
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # --- Título principal ---
        titulo_tag = soup.find("h1", class_="elementor-heading-title")
        titulo = titulo_tag.get_text(strip=True) if titulo_tag else "Sin título"

        # --- Subtítulo (resumen inicial) ---
        subtitulo_tag = soup.find("div", class_="elementor-widget-theme-post-excerpt")
        subtitulo = subtitulo_tag.get_text(strip=True) if subtitulo_tag else ""

        # --- Contenido del cuerpo ---
        parrafos = []
        if subtitulo:
            parrafos.append(subtitulo)  # se agrega el subtítulo al inicio

        cuerpo_div = soup.find("div", class_="elementor-widget-theme-post-content")
        if cuerpo_div:
            for p in cuerpo_div.find_all("p"):
                texto = p.get_text(strip=True)
                if texto and not texto.startswith("http"):
                    parrafos.append(texto)

        # --- Imagen destacada ---
        imagen_url = None
        img_widget = soup.find("div", class_="elementor-widget-theme-post-featured-image")
        if img_widget:
            img_tag = img_widget.find("img")
            if img_tag:
                # Tomamos la mejor calidad del srcset si existe
                if img_tag.get("srcset"):
                    srcset = img_tag["srcset"].split(",")
                    mejor_url = None
                    mejor_ancho = 0
                    for src in srcset:
                        url_img, ancho = src.strip().split(" ")
                        ancho = int(ancho.replace("w", ""))
                        if ancho > mejor_ancho:
                            mejor_ancho = ancho
                            mejor_url = url_img
                    imagen_url = mejor_url
                else:
                    imagen_url = img_tag.get("src")

        imagen_local = None
        imagen_optimizada = None
        
        imagenes_url = []

        if imagen_url:
            # Limpiar el nombre del archivo
            imagenes_url.append(imagen_url)
            base_name = re.sub(r'[^a-zA-Z0-9_-]', '', titulo[:60].replace(' ', '_'))
            nombre_original = f"{base_name}_original.jpg"
            nombre_optimizada = f"{base_name}_optimizada.jpg"

            # 🔹 Descargar y reescalar imagen original (sin optimizar)
            imagen_local = process_image(
                imagen_url, 
                nombre_original, 
                carpeta_imagenes
            )

            # 🔹 Crear versión optimizada
            if imagen_local:
                imagen_optimizada = optimize_image(
                    imagen_local,
                    nombre_optimizada,
                    carpeta_imagenes,
                    max_size_kb=50
                )

        imagenes_secundarias = []
        
        if cuerpo_div:
            for img_tag in cuerpo_div.find_all("img"):
                if len(imagenes_url) >= MAX_NEWS_IMAGES:
                    break
                src = None
                if img_tag.get("srcset"):
                    # Elegir la de mejor resolución
                    srcset = img_tag["srcset"].split(",")
                    mejor_url = None
                    mejor_ancho = 0
                    for src_data in srcset:
                        url_img, ancho = src_data.strip().split(" ")
                        ancho = int(ancho.replace("w", ""))
                        if ancho > mejor_ancho:
                            mejor_ancho = ancho
                            mejor_url = url_img
                    src = mejor_url
                elif img_tag.get("src"):
                    src = img_tag["src"]

                if src:
                    try:
                        imagenes_url.append(src)
                        # Guardar sin escalar ni optimizar
                        nombre_img = f"{re.sub(r'[^a-zA-Z0-9_-]', '', titulo[:50])}_sec_{len(imagenes_secundarias)+1}.jpg"
                        ruta_img = os.path.join(carpeta_imagenes, nombre_img)
                        resp_img = requests.get(src, headers=headers, timeout=10)
                        resp_img.raise_for_status()
                        with open(ruta_img, "wb") as f:
                            f.write(resp_img.content)
                        imagenes_secundarias.append(ruta_img)
                    except Exception as e:
                        print(f"[WARN] No se pudo descargar imagen secundaria: {e}")

        # --- Resultado final ---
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
