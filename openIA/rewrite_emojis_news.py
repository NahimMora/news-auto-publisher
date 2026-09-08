import json
import os
import sys
import time
import logging
from pathlib import Path
import re
import hashlib
import openai
from dotenv import load_dotenv

# Forzar UTF-8 en Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
openai.api_key = os.getenv("GEMINI_API_KEY")
openai.base_url = GEMINI_OPENAI_BASE_URL

SCRIPT_DIR = Path(__file__).parent.resolve()
BASE_DIR = SCRIPT_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.file_manager import load_json, save_json
from utils.logging_setup import configure_logger
from utils.text_encoding import repair_mojibake

DIRECTORIO = SCRIPT_DIR.parent / "data"

LOG_DIR = SCRIPT_DIR.parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / "rewrite_emojis_news.log"

logger = configure_logger(__name__, str(LOG_PATH))

GEMINI_RETRY_COUNT = int(os.getenv("GEMINI_RETRY_COUNT", "4"))
GEMINI_RETRY_SLEEP = int(os.getenv("GEMINI_RETRY_SLEEP", "5"))
GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "90"))
BATCH_SIZE = int(os.getenv("GEMINI_BATCH_SIZE", "3"))
STATE_PATH = SCRIPT_DIR.parent / "data" / "rewrite_emojis_state.json"
IG_POSTED_STATE_PATH = SCRIPT_DIR.parent / "data" / "ig_posted.json"
IG_FAILED_STATE_PATH = SCRIPT_DIR.parent / "data" / "ig_failed_uploads.json"
RETRY_AFTER_HOURS = int(os.getenv("GEMINI_RETRY_AFTER_HOURS", "24"))
MAX_FAILURES_BEFORE_SKIP = int(os.getenv("GEMINI_MAX_FAILURES_BEFORE_SKIP", "2"))

PROMPT = """
IMPORTANTE: Solo debes modificar el campo "texto_instagram".

Tu tarea:
1. Recibiras un objeto JSON con una clave "items".
2. Cada item tiene las claves "id", "titulo" y "texto_instagram".
3. SOLO modifica el contenido de "texto_instagram".
4. NO cambies "id".
5. NO inventes nuevas claves.
6. Devuelve EXCLUSIVAMENTE un objeto JSON con esta forma:
{"items":[{"id":0,"texto_instagram":"..."},{"id":1,"texto_instagram":"..."}]}

Para el campo "texto_instagram":
- El texto comienza repitiendo el titulo. Agrega 2-3 emojis relevantes AL INICIO de esa primera linea del titulo.
- Agrega 2-3 emojis expresivos y llamativos al INICIO de cada parrafo
- Usa emojis variados y relevantes al contenido (por ejemplo: newspaper, sparkles, fire, pin, check, star)
- Entre parrafos o al final de frases importantes, agrega emojis inline para dar enfasis visual
- NO cambies palabras ni estructura del contenido
- Manten todos los saltos de linea (\\n\\n) originales
- Para la linea final "Noticia completa en www.HolaSalta.com", agrega emojis al inicio

Ejemplo de transformacion del texto_instagram:

ANTES:
"Titulo de la noticia\\n\\nPrimer parrafo con datos importantes.\\n\\nSegundo parrafo con mas informacion.\\n\\nNoticia completa en www.HolaSalta.com"

DESPUES:
"[emoji] Titulo de la noticia\\n\\n[emoji][emoji] Primer parrafo con datos importantes. [emoji]\\n\\n[emoji][emoji] Segundo parrafo con mas informacion. [emoji]\\n\\n[emoji] Noticia completa en www.HolaSalta.com"

Crea un texto visualmente atractivo y dinamico, perfecto para Instagram. Usa emojis generosamente pero de forma coherente con el contenido.
"""


def limpiar_respuesta(contenido):
    contenido = re.sub(r'^```(?:json)?\s*\n', '', contenido, flags=re.MULTILINE)
    contenido = re.sub(r'\n```\s*$', '', contenido, flags=re.MULTILINE)
    return contenido.strip()


def _build_batch_payload(batch_original):
    return {
        "items": [
            {
                "id": idx,
                "titulo": repair_mojibake(item.get("titulo", "")),
                "texto_instagram": repair_mojibake(item.get("texto_instagram", "")),
            }
            for idx, item in enumerate(batch_original)
        ]
    }


def _extract_batch_items(parsed_response):
    if isinstance(parsed_response, list):
        return parsed_response

    if isinstance(parsed_response, dict):
        for key in ("items", "noticias", "data", "result"):
            items = parsed_response.get(key)
            if isinstance(items, list):
                return items

    return None


def _validate_batch_items(batch_original, batch_items):
    if not isinstance(batch_items, list):
        return False, "La respuesta no contiene una lista de items"

    if len(batch_original) != len(batch_items):
        return False, "El numero de objetos cambio"

    for idx, item in enumerate(batch_items):
        if not isinstance(item, dict):
            return False, f"El item {idx} no es un objeto"

        if item.get("id") != idx:
            return False, f"El id del item {idx} cambio"

        texto = item.get("texto_instagram")
        if not isinstance(texto, str) or not texto.strip():
            return False, f"texto_instagram invalido en item {idx}"

    return True, "OK"


def _merge_batch(batch_original, batch_items):
    merged = []
    for original, item in zip(batch_original, batch_items):
        updated = dict(original)
        updated["titulo"] = repair_mojibake(updated.get("titulo", ""))
        updated["texto_instagram"] = repair_mojibake(item["texto_instagram"])
        merged.append(updated)
    return merged


def _call_openai(data_original):
    for attempt in range(1, GEMINI_RETRY_COUNT + 1):
        try:
            return openai.chat.completions.create(
                model=GEMINI_MODEL,
                messages=[
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": data_original},
                ],
                response_format={"type": "json_object"},
                temperature=0,
                timeout=GEMINI_TIMEOUT,
            )
        except Exception as exc:
            logger.warning("Gemini error intento %s/%s: %s", attempt, GEMINI_RETRY_COUNT, exc)
            time.sleep(GEMINI_RETRY_SLEEP * attempt)
    return None


def _hash_text(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _hash_payload(payload):
    normalized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _hash_text(normalized)


def _load_state():
    data = load_json(str(STATE_PATH), default={})
    if not isinstance(data, dict):
        logger.warning("Estado de emojis invalido, se reinicia vacio.")
        return {}
    return data


def _save_state(state):
    try:
        save_json(str(STATE_PATH), state)
    except Exception as exc:
        logger.warning("No se pudo guardar estado: %s", exc)


def _load_ig_posted_keys():
    data = load_json(str(IG_POSTED_STATE_PATH), default={"posted": {}})
    if not isinstance(data, dict):
        return set()
    posted = data.get("posted")
    if not isinstance(posted, dict):
        return set()
    return set(posted.keys())


def _load_ig_failed_keys():
    data = load_json(str(IG_FAILED_STATE_PATH), default={"failed": {}})
    if not isinstance(data, dict):
        return set()
    failed = data.get("failed")
    if not isinstance(failed, dict):
        return set()
    return set(failed.keys())


def _has_publishable_instagram_media(item):
    image_urls = item.get("imagenes_url") or []
    if isinstance(image_urls, str):
        image_urls = [image_urls]
    if any(image_urls):
        return True

    image_ids = item.get("imagenes_file_id") or []
    if isinstance(image_ids, str):
        image_ids = [image_ids]
    return any(image_ids)


def _get_pending_batch_entries(items, posted_keys=None, failed_keys=None):
    posted_keys = posted_keys or set()
    failed_keys = failed_keys or set()
    pending = []

    for idx, item in enumerate(items or []):
        if not isinstance(item, dict):
            continue
        if not _has_publishable_instagram_media(item):
            continue

        ig_key = str(item.get("ig_key") or "").strip()
        if ig_key and (ig_key in posted_keys or ig_key in failed_keys):
            continue

        pending.append((idx, item))

    return pending


def procesar_archivo(ruta_archivo):
    ruta_archivo = Path(ruta_archivo).resolve()
    logger.info("Procesando: %s", ruta_archivo)

    with open(ruta_archivo, "r", encoding="utf-8") as f:
        data_original = f.read()

    datos_originales = json.loads(data_original)
    if not isinstance(datos_originales, list):
        raise ValueError(f"Formato invalido en {ruta_archivo}: se esperaba una lista JSON")

    file_hash = _hash_payload(datos_originales)
    state = _load_state()
    state_entry = state.get(str(ruta_archivo), {})
    retry_after = state_entry.get("retry_after")
    if retry_after and time.time() < retry_after:
        logger.warning("Saltando %s por retry_after", ruta_archivo)
        return

    posted_keys = _load_ig_posted_keys()
    failed_keys = _load_ig_failed_keys()
    pending_entries = _get_pending_batch_entries(datos_originales, posted_keys, failed_keys)
    skipped_done = len(datos_originales) - len(pending_entries)

    if not pending_entries:
        state[str(ruta_archivo)] = {
            "status": "skipped_no_pending",
            "last_hash": file_hash,
            "failures": 0,
            "retry_after": None,
            "updated_at": int(time.time()),
        }
        _save_state(state)
        logger.info("Archivo sin pendientes reales para Instagram, se omite: %s", ruta_archivo)
        return

    if state_entry.get("status") in {"ok", "skipped_no_pending"} and state_entry.get("last_hash") == file_hash:
        logger.info("Archivo ya procesado, se omite: %s", ruta_archivo)
        return

    datos_modificados = list(datos_originales)
    total = len(pending_entries)
    fallos = 0
    if skipped_done:
        logger.info(
            "Items omitidos por ya publicados/fallidos en Instagram: %s | pendientes a reescribir: %s",
            skipped_done,
            total,
        )

    for start in range(0, total, BATCH_SIZE):
        end = min(start + BATCH_SIZE, total)
        batch_entries = pending_entries[start:end]
        batch_original = [item for _, item in batch_entries]
        batch_text = json.dumps(_build_batch_payload(batch_original), ensure_ascii=False)

        response = _call_openai(batch_text)
        if response is None:
            logger.error("Gemini fallo tras reintentos (batch %s-%s)", start, end)
            fallos += 1
            continue

        contenido = response.choices[0].message.content.strip()
        contenido = limpiar_respuesta(contenido)

        try:
            parsed = json.loads(contenido)
        except Exception as e:
            logger.error("El modelo devolvio JSON invalido (batch %s-%s).", start, end)
            logger.error("Primeros 500 caracteres: %s", contenido[:500])
            logger.error("Ultimos 200 caracteres: %s", contenido[-200:])
            fallos += 1
            continue

        batch_items = _extract_batch_items(parsed)
        es_valido, mensaje = _validate_batch_items(batch_original, batch_items)
        if not es_valido:
            logger.error("Validacion fallo (batch %s-%s): %s", start, end, mensaje)
            fallos += 1
            continue

        batch_mod = _merge_batch(batch_original, batch_items)
        for (original_idx, _), updated_item in zip(batch_entries, batch_mod):
            datos_modificados[original_idx] = updated_item
        save_json(str(ruta_archivo), datos_modificados)
        logger.info("Batch %s-%s OK", start, end)

    status = "ok" if fallos == 0 else "partial"
    new_hash = _hash_payload(datos_modificados)
    failures = 0 if fallos == 0 else int(state_entry.get("failures", 0)) + 1

    retry_after_ts = None
    if failures >= MAX_FAILURES_BEFORE_SKIP:
        retry_after_ts = time.time() + (RETRY_AFTER_HOURS * 3600)
        logger.warning("Se alcanzaron %s fallos, se salta por %s horas", failures, RETRY_AFTER_HOURS)

    state[str(ruta_archivo)] = {
        "status": status,
        "last_hash": new_hash,
        "failures": failures,
        "retry_after": retry_after_ts,
        "updated_at": int(time.time()),
    }
    _save_state(state)

    logger.info("Archivo procesado con estado: %s", status)


def procesar_todos_los_json():
    if not DIRECTORIO.exists():
        logger.error("No existe el directorio %s", DIRECTORIO)
        return

    if not openai.api_key:
        logger.error("GEMINI_API_KEY no configurada")
        return

    encontrados = 0
    exitosos = 0
    archivos = sorted([f for f in os.listdir(DIRECTORIO)
                       if f.startswith("noticias_instagram_") and f.endswith(".json")])

    for archivo in archivos:
        encontrados += 1
        ruta = DIRECTORIO / archivo
        try:
            procesar_archivo(ruta)
            exitosos += 1
        except Exception as e:
            logger.error("Fallo al procesar %s: %s", archivo, e)
            continue

    if encontrados == 0:
        logger.warning("No se encontraron archivos que comiencen con 'noticias_instagram_'.")
    else:
        logger.info("Procesados OK: %s/%s", exitosos, encontrados)
        if exitosos < encontrados:
            logger.warning("Fallaron: %s", encontrados - exitosos)


if __name__ == "__main__":
    procesar_todos_los_json()
