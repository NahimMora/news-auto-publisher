import json
import os
import re
import sys
import time
import logging
from datetime import datetime
import unicodedata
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
from utils.news_filters import (
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    register_filtered_news,
)
from utils.logging_setup import configure_logger

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(LOG_DIR, "rewrite_news.log")

logger = configure_logger(__name__, LOG_PATH, stream=sys.stdout)

GEMINI_RETRY_COUNT = int(os.getenv("GEMINI_RETRY_COUNT", "4"))
GEMINI_RETRY_SLEEP = int(os.getenv("GEMINI_RETRY_SLEEP", "3"))
GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "60"))

SESSION = requests.Session()

MAX_TITLE_CHARS = 100
MAX_LOCALITY_HASHTAGS = 1

LOCALITY_RULES = [
    {"hashtag": "#RosarioDeLaFrontera", "aliases": ["Rosario de la Frontera"]},
    {"hashtag": "#RosarioDeLerma", "aliases": ["Rosario de Lerma"]},
    {"hashtag": "#SalvadorMazza", "aliases": ["Profesor Salvador Mazza", "Salvador Mazza"]},
    {"hashtag": "#GeneralGuemes", "aliases": ["General Guemes", "General Güemes", "Guemes", "Güemes"]},
    {"hashtag": "#JoaquinVGonzalez", "aliases": ["Joaquin V. Gonzalez", "Joaquin V Gonzalez", "Joaquín V. González", "Joaquín V González"]},
    {"hashtag": "#HipolitoYrigoyen", "aliases": ["Hipolito Yrigoyen", "Hipólito Yrigoyen"]},
    {"hashtag": "#GeneralMosconi", "aliases": ["General Mosconi", "Mosconi"]},
    {"hashtag": "#SanAntonioDeLosCobres", "aliases": ["San Antonio de los Cobres"]},
    {"hashtag": "#CampoQuijano", "aliases": ["Campo Quijano"]},
    {"hashtag": "#ColoniaSantaRosa", "aliases": ["Colonia Santa Rosa"]},
    {"hashtag": "#CoronelMoldes", "aliases": ["Coronel Moldes"]},
    {"hashtag": "#LaCaldera", "aliases": ["La Caldera"]},
    {"hashtag": "#LaMerced", "aliases": ["La Merced"]},
    {"hashtag": "#LasLajitas", "aliases": ["Las Lajitas"]},
    {"hashtag": "#RosarioDeLerma", "aliases": ["Valle de Lerma"]},
    {"hashtag": "#ElCarril", "aliases": ["El Carril"]},
    {"hashtag": "#ElBordo", "aliases": ["El Bordo"]},
    {"hashtag": "#Embarcacion", "aliases": ["Embarcacion", "Embarcación"]},
    {"hashtag": "#SanLorenzo", "aliases": ["San Lorenzo"]},
    {"hashtag": "#Vaqueros", "aliases": ["Vaqueros"]},
    {"hashtag": "#Cafayate", "aliases": ["Cafayate"]},
    {"hashtag": "#Chicoana", "aliases": ["Chicoana"]},
    {"hashtag": "#Cerrillos", "aliases": ["Cerrillos"]},
    {"hashtag": "#Pichanal", "aliases": ["Pichanal"]},
    {"hashtag": "#Tartagal", "aliases": ["Tartagal"]},
    {"hashtag": "#Aguaray", "aliases": ["Aguaray"]},
    {"hashtag": "#Metan", "aliases": ["San Jose de Metan", "San José de Metán", "Metan", "Metán"]},
    {"hashtag": "#Oran", "aliases": ["San Ramon de la Nueva Oran", "San Ramón de la Nueva Orán", "Oran", "Orán"]},
    {"hashtag": "#Capital", "aliases": ["Salta Capital", "Ciudad de Salta", "Capital"]},
]

LOCALITY_ALIASES_BY_HASHTAG = {}
for rule in LOCALITY_RULES:
    LOCALITY_ALIASES_BY_HASHTAG.setdefault(rule["hashtag"], [])
    for alias in rule["aliases"]:
        if alias not in LOCALITY_ALIASES_BY_HASHTAG[rule["hashtag"]]:
            LOCALITY_ALIASES_BY_HASHTAG[rule["hashtag"]].append(alias)

# ---------------------------------------------------------------------
# PROMPT - Solo titulo sensacionalista (ASCII)
# ---------------------------------------------------------------------
PROMPT = """Sos un redactor policial sensacionalista experto de un portal digital de Salta, Argentina. Tu trabajo es crear titulos IMPACTANTES pero 100% VERIDICOS.

REGLAS ABSOLUTAS:
- No inventar hechos que no esten en el contenido
- No usar "banda" si el texto dice "dos hombres" o "tres hombres"
- No agregar adjetivos no mencionados
- No cambiar cronologia
- No cambiar naturaleza del delito
- No mencionar armas si no estan en el original
- No uses signos de exclamacion, mejor usa :
- Asegurate de respetar donde van las mayusculas
- Maximo un hashtag de localidad por titulo
- Usa hashtag solo si hay una unica localidad clara y central en la noticia
- Si la nota menciona varias localidades, operativos provinciales o una lista de lugares, no uses hashtags
- Nunca dejes hashtags de localidad al final del titulo
- No repitas la localidad en formato texto al inicio si ya esta marcada con hashtag
- Formato correcto: "#Capital Detenido en Villa Lavalle por robo"
- Formato incorrecto: "Detenido en Villa Lavalle por robo #Capital"
- Formato incorrecto: "Cafayate: Detienen a dos hombres con droga #Cafayate"
- Formato incorrecto: "#Capital #Oran #Metan Operativo provincial con demorados"

HASHTAGS DE LOCALIDADES (usa como maximo uno, solo si corresponde):
- Oran -> #Oran
- Tartagal -> #Tartagal
- Rosario de la Frontera -> #RosarioDeLaFrontera
- Rosario de Lerma -> #RosarioDeLerma
- General Guemes / Guemes -> #GeneralGuemes
- Pichanal -> #Pichanal
- Capital / Salta Capital / Ciudad de Salta -> #Capital
- San Lorenzo -> #SanLorenzo
- Metan -> #Metan
- Cafayate -> #Cafayate
- Chicoana -> #Chicoana
- Cerrillos -> #Cerrillos
- Campo Quijano -> #CampoQuijano
- Salvador Mazza / Profesor Salvador Mazza -> #SalvadorMazza
- Aguaray -> #Aguaray
- General Mosconi / Mosconi -> #GeneralMosconi
- Embarcacion -> #Embarcacion
- Joaquin V. Gonzalez -> #JoaquinVGonzalez
- Hipolito Yrigoyen -> #HipolitoYrigoyen
- Coronel Moldes -> #CoronelMoldes
- La Merced -> #LaMerced
- La Caldera -> #LaCaldera
- El Carril -> #ElCarril
- El Bordo -> #ElBordo
- Las Lajitas -> #LasLajitas
- Vaqueros -> #Vaqueros
- Colonia Santa Rosa -> #ColoniaSantaRosa
- San Antonio de los Cobres -> #SanAntonioDeLosCobres

Maximo 100 caracteres en total, incluyendo el hashtag si corresponde.
No cortes frases: redacta un titulo breve, natural y completo.
Si hay mas de una localidad relevante, redacta sin hashtags.
Formato de respuesta: {"titulo": "tu titulo con hashtags"}.
"""


def _normalize_text(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _find_locality_hashtags(*texts):
    normalized_parts = [_normalize_text(text) for text in texts if text]
    if not normalized_parts:
        return []

    haystack = f" {' '.join(normalized_parts)} "
    matches = []

    for hashtag, aliases in LOCALITY_ALIASES_BY_HASHTAG.items():
        positions = []
        for alias in aliases:
            alias_norm = _normalize_text(alias)
            if not alias_norm:
                continue
            position = haystack.find(f" {alias_norm} ")
            if position != -1:
                positions.append(position)
        if positions:
            matches.append((min(positions), hashtag))

    matches.sort(key=lambda item: item[0])
    return [hashtag for _, hashtag in matches]


def _find_known_hashtags_in_title(title):
    known_hashtags = set(LOCALITY_ALIASES_BY_HASHTAG)
    matches = []
    for hashtag in re.findall(r"#[A-Za-z0-9_]+", title or ""):
        if hashtag in known_hashtags and hashtag not in matches:
            matches.append(hashtag)
    return matches


def _select_locality_hashtags(title, titulo_original="", primer_parrafo=""):
    matches = []
    for hashtag in _find_known_hashtags_in_title(title) + _find_locality_hashtags(
        titulo_original,
        primer_parrafo,
        title,
    ):
        if hashtag not in matches:
            matches.append(hashtag)

    if len(matches) != 1:
        return []

    return matches[:MAX_LOCALITY_HASHTAGS]


def _strip_all_hashtags(title):
    cleaned = re.sub(r"(?:^|\s)#[A-Za-z0-9_]+", " ", title or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _strip_leading_locality_label(title):
    cleaned = (title or "").strip()
    all_aliases = []
    for aliases in LOCALITY_ALIASES_BY_HASHTAG.values():
        all_aliases.extend(aliases)

    all_aliases = sorted(set(all_aliases), key=len, reverse=True)
    if not all_aliases:
        return cleaned

    alias_pattern = "|".join(re.escape(alias) for alias in all_aliases)
    pattern = re.compile(rf"^\s*(?:{alias_pattern})\s*[:\-\|\u2013\u2014]\s*", re.IGNORECASE)

    previous = None
    while cleaned and cleaned != previous:
        previous = cleaned
        cleaned = pattern.sub("", cleaned).strip()

    return cleaned


def _clean_title_text(title):
    cleaned = (title or "").strip()
    cleaned = re.sub(r"\s+([:;,])", r"\1", cleaned)
    cleaned = re.sub(r"([:;,])(?=[^\s])", r"\1 ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"^[\s:;,\-\|]+", "", cleaned)
    cleaned = re.sub(r"[\s:;,\-\|]+$", "", cleaned)
    return cleaned.strip()


def _normalize_locality_title(title, titulo_original="", primer_parrafo=""):
    hashtags = _select_locality_hashtags(title, titulo_original, primer_parrafo)

    cleaned_title = _strip_all_hashtags(title)
    cleaned_title = _strip_leading_locality_label(cleaned_title)
    cleaned_title = _clean_title_text(cleaned_title)

    if not cleaned_title:
        cleaned_title = _clean_title_text(_strip_leading_locality_label(_strip_all_hashtags(titulo_original)))

    prefix = " ".join(hashtags)
    if prefix and cleaned_title:
        return f"{prefix} {cleaned_title}".strip()
    if prefix:
        return prefix
    return cleaned_title or (title or "").strip()


def _title_within_limit(title):
    return len(title or "") <= MAX_TITLE_CHARS


def _shorten_title_with_openai(title, titulo_original, primer_parrafo):
    contexto = (
        f"Titulo actual: {title}\n"
        f"Titulo original: {titulo_original}\n"
        f"Primer parrafo: {primer_parrafo}"
    )
    payload = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": "Sos un editor de titulos policiales. Responde siempre con JSON valido.",
            },
            {
                "role": "user",
                "content": (
                    f"Reescribi el titulo en maximo {MAX_TITLE_CHARS} caracteres.\n"
                    "Debe quedar como una frase completa, natural y veridica.\n"
                    "No lo acortes cortando el final de la frase.\n"
                    "Mantene como maximo un hashtag de localidad al comienzo, solo si corresponde.\n"
                    'Formato de respuesta: {"titulo": "titulo corregido"}.\n\n'
                    f"CONTENIDO:\n{contexto}"
                ),
            },
        ],
        "temperature": 0.2,
        "max_tokens": 80,
    }

    data = _request_openai(payload)
    if not data:
        return title

    try:
        content = data["choices"][0]["message"]["content"].strip()
        resultado = json.loads(content)
        candidate = _normalize_locality_title(resultado.get("titulo", ""), titulo_original, primer_parrafo)
    except Exception as exc:
        logger.warning("Error parseando titulo corto: %s", exc)
        return title

    if _title_within_limit(candidate):
        return candidate

    logger.warning("Titulo corto aun excede %s caracteres: %r", MAX_TITLE_CHARS, candidate)
    return title


def estimar_costos(num_noticias):
    if num_noticias <= 0:
        return {
            "noticias": 0,
            "tokens_input": 0,
            "tokens_output": 0,
            "costo_input_usd": 0.0,
            "costo_output_usd": 0.0,
            "costo_total_usd": 0.0,
            "costo_por_noticia_usd": 0.0,
        }

    tokens_prompt = 850
    tokens_respuesta = 40

    total_input = num_noticias * tokens_prompt
    total_output = num_noticias * tokens_respuesta

    costo_input = (total_input / 1_000_000) * 0.25
    costo_output = (total_output / 1_000_000) * 1.50
    costo_total = costo_input + costo_output

    return {
        "noticias": num_noticias,
        "tokens_input": total_input,
        "tokens_output": total_output,
        "costo_input_usd": round(costo_input, 4),
        "costo_output_usd": round(costo_output, 4),
        "costo_total_usd": round(costo_total, 4),
        "costo_por_noticia_usd": round(costo_total / num_noticias, 5),
    }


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


def call_openai_safe(titulo_original, primer_parrafo):
    contexto = f"Titulo original: {titulo_original}\nPrimer parrafo: {primer_parrafo}"

    payload = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Sos un experto en titulos policiales sensacionalistas. Responde siempre con JSON valido."},
            {"role": "user", "content": f"{PROMPT}\n\nCONTENIDO:\n{contexto}"},
        ],
        "temperature": 0.4,
        "max_tokens": 80,
    }

    data = _request_openai(payload)
    if not data:
        logger.error("Fallo Gemini, se mantiene titulo original")
        normalized = _normalize_locality_title(titulo_original, titulo_original, primer_parrafo)
        return _shorten_title_with_openai(normalized, titulo_original, primer_parrafo)

    try:
        content = data["choices"][0]["message"]["content"].strip()
        resultado = json.loads(content)
        if "titulo" not in resultado:
            logger.warning("JSON sin campo 'titulo'")
            normalized = _normalize_locality_title(titulo_original, titulo_original, primer_parrafo)
        else:
            normalized = _normalize_locality_title(resultado["titulo"], titulo_original, primer_parrafo)
    except Exception as exc:
        logger.warning("Error parseando respuesta: %s", exc)
        normalized = _normalize_locality_title(titulo_original, titulo_original, primer_parrafo)

    if not _title_within_limit(normalized):
        return _shorten_title_with_openai(normalized, titulo_original, primer_parrafo)
    return normalized


def procesar_archivo(ruta):
    logger.info("Procesando: %s", ruta)

    noticias = load_json(ruta, default=[])
    if not isinstance(noticias, list):
        logger.warning("Archivo invalido: %s", ruta)
        return

    blocked_body_keywords = load_blocked_body_keywords()
    noticias_filtradas = []
    noticias_para_rewrite = []
    for noticia in noticias:
        matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
        if matched_keywords:
            register_filtered_news(
                noticia,
                matched_keywords,
                stage="rewrite_pp",
                source="prensa_policia",
            )
            noticias_filtradas.append((noticia, matched_keywords))
            continue
        noticias_para_rewrite.append(noticia)

    for noticia, matched_keywords in noticias_filtradas:
        logger.info(
            "Noticia omitida por keyword en cuerpo antes del rewrite: %s | %s",
            noticia.get("titulo", ""),
            ", ".join(matched_keywords),
        )

    num_noticias = len(noticias_para_rewrite)
    estimacion = estimar_costos(num_noticias)
    logger.info("Noticias: %s | Costo estimado USD: %s", estimacion["noticias"], estimacion["costo_total_usd"])

    noticias_procesadas = []

    for i, noticia in enumerate(noticias_para_rewrite, start=1):
        titulo_original = noticia.get("titulo", "")
        parrafos = noticia.get("parrafos", [])
        primer_parrafo = parrafos[0] if parrafos else ""

        try:
            nuevo_titulo = call_openai_safe(titulo_original, primer_parrafo)
            noticia_modificada = noticia.copy()
            noticia_modificada["titulo"] = nuevo_titulo
            noticias_procesadas.append(noticia_modificada)
            logger.info("Noticia %s/%s OK", i, num_noticias)
        except Exception as exc:
            logger.warning("Falla en noticia %s: %s", i, exc)
            noticias_procesadas.append(noticia)

    if noticias_procesadas:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
        directorio = os.path.dirname(ruta)
        salida = os.path.join(directorio, f"nuevas_noticias_pp_{timestamp}.json")

        save_json(salida, noticias_procesadas)
        logger.info("Archivo generado: %s | Procesadas: %s", salida, len(noticias_procesadas))
    else:
        logger.info("No quedaron noticias publicables tras aplicar el filtro de cuerpo.")

    try:
        os.remove(ruta)
        logger.info("Archivo fuente eliminado tras procesarse: %s", ruta)
    except OSError as exc:
        logger.warning("No se pudo eliminar archivo fuente %s: %s", ruta, exc)


if __name__ == "__main__":
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "data")

    archivo = os.path.join(DATA_PATH, "noticias_norewrite_pp.json")

    if not os.path.exists(archivo):
        logger.info("No hay archivo pendiente para rewrite: %s", archivo)
        sys.exit(0)

    procesar_archivo(archivo)
