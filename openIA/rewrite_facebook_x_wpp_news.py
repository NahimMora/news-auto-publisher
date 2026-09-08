import json
import os
import sys
import time
import logging
from datetime import datetime
import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
GEMINI_CHAT_COMPLETIONS_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.file_manager import load_json, save_json
from utils.logging_setup import configure_logger

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "rewrite_facebook_x_wpp_news.log")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

GEMINI_RETRY_COUNT = int(os.getenv("GEMINI_RETRY_COUNT", "4"))
GEMINI_RETRY_SLEEP = int(os.getenv("GEMINI_RETRY_SLEEP", "3"))
GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "60"))

SESSION = requests.Session()


def _request_openai(payload):
    if not API_KEY:
        logger.error("GEMINI_API_KEY no configurada")
        return None

    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }

    for attempt in range(1, GEMINI_RETRY_COUNT + 1):
        try:
            r = SESSION.post(
                GEMINI_CHAT_COMPLETIONS_URL,
                headers=headers,
                json=payload,
                timeout=GEMINI_TIMEOUT,
            )
        except requests.RequestException as exc:
            logger.warning("Gemini error intento %s/%s: %s", attempt, GEMINI_RETRY_COUNT, exc)
            time.sleep(GEMINI_RETRY_SLEEP)
            continue

        if r.status_code in (429, 500, 502, 503, 504):
            logger.warning("Gemini HTTP %s intento %s/%s", r.status_code, attempt, GEMINI_RETRY_COUNT)
            time.sleep(GEMINI_RETRY_SLEEP)
            continue

        if r.status_code != 200:
            logger.warning("Gemini HTTP %s: %s", r.status_code, r.text[:300])
            return None

        try:
            return r.json()
        except ValueError:
            logger.warning("Respuesta Gemini no JSON")
            return None

    return None


def generar_post_facebook(titulo, primer_parrafo, link):
    prompt_fb = f"""
Sos un editor digital experto en Facebook para un medio de noticias de Salta.
Tu tarea es convertir el titulo y primer parrafo en un post con alto engagement.

Reglas:
- No inventar datos.
- Texto breve, claro y emocional.
- Primera linea: hook fuerte sin sensacionalismo falso.
- 2 lineas explicando por que importa la noticia.
- 1 dato relevante extraido del primer parrafo.
- Cerrar con una pregunta que incentive comentarios.
- Nada de hashtags.
- El link va SOLO al final.

Contenido:
Titulo: {titulo}
Primer parrafo: {primer_parrafo}

Formato de salida:
{{"post": "texto final optimizado"}}
"""

    payload = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Sos un experto en escribir posts virales para Facebook."},
            {"role": "user", "content": prompt_fb},
        ],
        "temperature": 0.6,
        "max_tokens": 220,
    }

    data = _request_openai(payload)
    if not data:
        return f"{titulo}\n\n {link}"

    try:
        contenido = data["choices"][0]["message"]["content"]
        obj = json.loads(contenido)
        texto = obj["post"].strip()
        texto += f"\n\n {link}"
        return texto
    except Exception as exc:
        logger.warning("Error parseando post FB: %s", exc)
        return f"{titulo}\n\n {link}"


def procesar_archivo(ruta):
    logger.info("Procesando archivo: %s", ruta)

    noticias = load_json(ruta, default=[])
    if not isinstance(noticias, list):
        logger.warning("Archivo invalido: %s", ruta)
        return

    posts_finales = []

    for idx, noticia in enumerate(noticias, start=1):
        titulo = noticia.get("titulo", "")
        parrafos = noticia.get("parrafos", [])
        primer_parrafo = parrafos[0] if parrafos else ""
        link = noticia.get("link", "")

        post_fb = generar_post_facebook(titulo, primer_parrafo, link)

        posts_finales.append({
            "post": post_fb,
            "link": link,
        })
        logger.info("Post %s/%s OK", idx, len(noticias))

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    salida = os.path.join(os.path.dirname(ruta), f"fb_posts_{timestamp}.json")

    save_json(salida, posts_finales)

    logger.info("Archivo generado: %s | Total posts: %s", salida, len(posts_finales))


if __name__ == "__main__":
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "data")

    archivo = os.path.join(DATA_PATH, "noticias_norewrite_pp.json")

    if not os.path.exists(archivo):
        logger.error("Archivo no encontrado: %s", archivo)
        sys.exit(1)

    procesar_archivo(archivo)
