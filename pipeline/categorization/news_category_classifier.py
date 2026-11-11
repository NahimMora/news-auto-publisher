import json
import logging
import re
import unicodedata
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)


class NewsCategoryClassifier:
    """Hybrid classifier (heuristics first, AI fallback) with fail-safe behavior."""

    CATEGORY_TO_WIX_ID = {
        "Salta": "0d80fe16-527a-4e1e-89e3-6a85d1dc22bd",
        "Policiales": "e278b6f7-9daf-41e1-8498-7f1a812990cc",
        "Deportes": "54430c17-c623-4df7-ae39-8c99152b6389",
    }
    DEFAULT_LABEL = "Salta"
    VALID_LABELS = set(CATEGORY_TO_WIX_ID.keys()) | {"None"}

    CACHE_MAXSIZE = 5000

    POLICE_STRONG_KEYWORDS = (
        "detenido", "detenida", "detenidos", "detenidas", "detuvieron",
        "detienen", "detiene", "detencion", "detenciones", "demorado",
        "demorada", "homicidio", "homicidios", "asesinato", "femicidio",
        "crimen", "crimenes", "robo", "robos", "robaron", "hurtaron",
        "hurto", "hurtos", "asaltaron", "asalto", "allanamiento",
        "allanamientos", "allanaron", "secuestro", "secuestraron", "droga",
        "drogas", "narcotrafico", "fiscal", "fiscales", "fiscalia",
        "imputado", "imputada", "imputaron", "acusado", "acusada",
        "condenado", "condenada",
    )
    POLICE_ACTION_KEYWORDS = (
        "operativo", "operativos", "procedimiento", "procedimientos",
    )
    POLICE_CONTEXT_KEYWORDS = (
        "policia", "policias", "policial", "policiales", "investigacion", "causa",
        "justicia", "judicial", "judiciales", "delito", "delitos",
    )
    SPORT_KEYWORDS = (
        "partido", "gol", "goles", "liga", "torneo", "campeonato",
        "futbol", "deportes", "deportivo", "deportiva", "basquet", "voley",
        "tenis", "rugby", "boxeo", "seleccion", "atleta",
    )
    CIVIC_KEYWORDS = (
        "descacharrado", "vecinal", "municipalidad", "municipal", "barrio",
        "barrios", "capacitacion", "obra", "obras", "salud", "hospital",
        "escuela", "escuelas", "servicio", "servicios", "gobierno",
        "provincia", "vecino", "vecinos", "jornada", "comunidad",
        "educacion",
    )

    _JSON_BLOCK_RE = re.compile(r"\{[\s\S]*?\}")

    _SYSTEM_PROMPT = (
        "Sos un clasificador de noticias para un portal de Salta, Argentina. "
        "Debes elegir UNA sola categoria usando el titulo y el extracto.\n\n"
        "Categorias validas:\n"
        "- Policiales: crimenes, homicidios, operativos policiales, casos judiciales, detenciones, investigaciones.\n"
        "- Deportes: eventos deportivos, partidos, equipos, jugadores, campeonatos.\n"
        "- Salta: noticias generales de la provincia de Salta que no entren en otras categorias.\n\n"
        "Regla clave: 'operativo' solo corresponde Policiales si el contexto indica policia, delito o justicia. "
        "Operativos municipales, sanitarios o vecinales corresponden Salta.\n"
        "Si no hay certeza suficiente, responde None.\n\n"
        "Responde SIEMPRE JSON estricto con este formato exacto:\n"
        '{"category":"Policiales"}\n\n'
        'Valores permitidos para "category": '
        "Policiales, Deportes, Salta, None."
    )

    def __init__(self, openai_client):
        self.openai_client = openai_client
        self._cache: OrderedDict[str, tuple[str, ...]] = OrderedDict()

    def classify_title(self, title: str) -> list[str]:
        """Backward-compatible wrapper for callers that only have a title."""
        return self.classify_news(title, None)

    def classify_news(self, title: str, excerpt: str | None = None) -> list[str]:
        """
        Returns a list with zero or one Wix category ID.
        Never raises exceptions.
        """
        try:
            raw_title = self._coerce_text(title)
            raw_excerpt = self._coerce_text(excerpt)
            raw_combined = " ".join(part for part in (raw_title, raw_excerpt) if part).strip()
            if not raw_combined or len(raw_combined) < 5:
                logger.info("Clasificacion omitida: texto vacio o muy corto.")
                return []

            normalized_title = self._normalize_text(raw_title)
            normalized_excerpt = self._normalize_text(raw_excerpt)
            normalized_text = " ".join(
                part for part in (normalized_title, normalized_excerpt) if part
            ).strip()
            if not normalized_text or len(normalized_text) < 5:
                logger.info("Clasificacion omitida: texto normalizado invalido.")
                return []

            cache_key = f"{normalized_title}\n{normalized_excerpt}"
            cached_result = self._cache_get(cache_key)
            if cached_result is not None:
                logger.debug("Cache hit para noticia normalizada: %s", cache_key)
                return cached_result

            heuristic_label = self._classify_by_heuristics(normalized_text)
            if heuristic_label:
                logger.debug("Heuristic classification hit: %s", heuristic_label)
                result = self._label_to_result(heuristic_label)
                self._cache_set(cache_key, result)
                return result

            logger.debug("AI classification used for news: %s", normalized_text)
            ai_label = self._classify_by_ai(raw_title, raw_excerpt)
            if not ai_label or ai_label == "None":
                ai_label = self.DEFAULT_LABEL
            result = self._label_to_result(ai_label)
            self._cache_set(cache_key, result)
            return result
        except Exception as exc:
            logger.exception("Fallo inesperado en classify_news: %s", exc)
            return self._label_to_result(self.DEFAULT_LABEL)

    def _classify_by_heuristics(self, normalized_text: str) -> str | None:
        try:
            if self._contains_keywords(normalized_text, self.POLICE_STRONG_KEYWORDS):
                return "Policiales"
            if (
                self._contains_keywords(normalized_text, self.POLICE_ACTION_KEYWORDS)
                and self._contains_keywords(normalized_text, self.POLICE_CONTEXT_KEYWORDS)
            ):
                return "Policiales"
            if self._contains_keywords(normalized_text, self.SPORT_KEYWORDS):
                return "Deportes"
            if self._contains_keywords(normalized_text, self.CIVIC_KEYWORDS):
                return "Salta"
            return None
        except Exception as exc:
            logger.warning("Fallo heuristico, se intentara fallback AI: %s", exc)
            return None

    def _classify_by_ai(self, title: str, excerpt: str | None = None) -> str | None:
        if self.openai_client is None:
            logger.warning("AI fallback no disponible: openai_client no configurado.")
            return None

        raw_content = self._call_openai(title, excerpt)
        if not raw_content:
            logger.warning("AI failure fallback: respuesta vacia o error.")
            return None

        return self._parse_category_label(raw_content)

    def _call_openai(self, title: str, excerpt: str | None = None) -> str | None:
        try:
            response = self.openai_client.chat.completions.create(
                model="gemini-3.1-flash-lite",
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": self._SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f'Titulo: "{self._truncate_for_prompt(title)}"\n'
                            f'Extracto: "{self._truncate_for_prompt(excerpt)}"'
                        ),
                    },
                ],
                temperature=0,
                max_tokens=50,
                timeout=5,
            )
            return self._extract_content(response)
        except TimeoutError as exc:
            logger.warning("Timeout clasificando categoria: %s", exc)
            return None
        except Exception as exc:
            logger.warning("Error OpenAI en clasificacion: %s", exc)
            return None

    def _extract_content(self, response: Any) -> str | None:
        try:
            choices = getattr(response, "choices", None)
            if choices is None and isinstance(response, dict):
                choices = response.get("choices")
            if not choices:
                logger.warning("Respuesta OpenAI sin choices.")
                return None

            first_choice = choices[0]
            message = getattr(first_choice, "message", None)
            if message is None and isinstance(first_choice, dict):
                message = first_choice.get("message")

            content = None
            if isinstance(message, dict):
                content = message.get("content")
            else:
                content = getattr(message, "content", None)

            if isinstance(content, list):
                parts = []
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        parts.append(part["text"])
                content = "".join(parts)

            if not isinstance(content, str):
                logger.warning("Respuesta OpenAI sin contenido de texto.")
                return None

            return self._strip_markdown_fences(content).strip()
        except Exception as exc:
            logger.warning("No se pudo extraer contenido OpenAI: %s", exc)
            return None

    def _parse_category_label(self, raw_content: str) -> str | None:
        candidates = self._extract_json_candidates(raw_content)
        if not candidates:
            logger.warning("No se encontraron bloques JSON en la respuesta AI.")
            return None

        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except Exception:
                continue

            if not isinstance(parsed, dict):
                continue

            category = parsed.get("category")
            if not isinstance(category, str):
                continue

            category = category.strip()
            if category not in self.VALID_LABELS:
                logger.warning("Categoria no permitida: %s", category)
                return None
            return category

        logger.warning("JSON invalido en clasificacion AI.")
        return None

    def _extract_json_candidates(self, raw_content: str) -> list[str]:
        try:
            text = self._strip_markdown_fences(str(raw_content or "").strip())
            matches = [m.group(0) for m in self._JSON_BLOCK_RE.finditer(text)]
            if matches:
                return matches
            return [text] if text else []
        except Exception:
            return []

    def _label_to_result(self, category_label: str | None) -> list[str]:
        try:
            if not category_label or category_label == "None":
                return []
            category_id = self.CATEGORY_TO_WIX_ID.get(category_label)
            if not category_id:
                logger.warning("Categoria desconocida recibida: %s", category_label)
                return []
            return [category_id]
        except Exception:
            return []

    def _cache_get(self, key: str) -> list[str] | None:
        try:
            cached = self._cache.get(key)
            if cached is None:
                return None
            self._cache.move_to_end(key)
            return list(cached)
        except Exception:
            return None

    def _cache_set(self, key: str, value: list[str]) -> None:
        try:
            if not isinstance(value, list):
                value = []
            safe_value = tuple(value[:1])
            self._cache[key] = safe_value
            self._cache.move_to_end(key)
            while len(self._cache) > self.CACHE_MAXSIZE:
                self._cache.popitem(last=False)
        except Exception as exc:
            logger.warning("No se pudo actualizar cache de categorias: %s", exc)

    def _contains_keywords(self, normalized_title: str, keywords: tuple[str, ...]) -> bool:
        for keyword in keywords:
            normalized_keyword = self._normalize_text(keyword)
            if not normalized_keyword:
                continue
            if " " in normalized_keyword:
                if normalized_keyword in normalized_title:
                    return True
                continue
            pattern = r"\b" + re.escape(normalized_keyword) + r"\b"
            if re.search(pattern, normalized_title):
                return True
        return False

    @staticmethod
    def _coerce_text(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value.strip()
        return str(value).strip()

    @staticmethod
    def _truncate_for_prompt(value: str | None, max_chars: int = 1200) -> str:
        text = str(value or "").strip()
        if len(text) <= max_chars:
            return text
        return text[:max_chars].rsplit(" ", 1)[0].strip()

    @staticmethod
    def _normalize_text(value: str) -> str:
        text = str(value or "")
        text = unicodedata.normalize("NFD", text)
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
        text = text.lower()
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def _strip_markdown_fences(value: str) -> str:
        text = value.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines:
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            return "\n".join(lines).strip()
        return text
