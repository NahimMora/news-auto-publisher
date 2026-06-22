import json
import os
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import requests

from utils.file_manager import load_json, save_json


LISTING_URL = "https://www.salta.gob.ar/prensa"
GENERAL_INTERNET_CHECK_URL = "https://www.google.com/generate_204"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36"
)


@dataclass
class SaltaGobConfig:
    enabled: bool
    user_agent: str
    max_notes_per_cycle: int
    download_main_image: bool
    download_secondary_images: bool
    listing_timeout: int
    note_timeout: int
    image_timeout: int
    delay_before_first_note_min: int
    delay_before_first_note_max: int
    delay_between_notes_min: int
    delay_between_notes_max: int
    delay_before_image_min: int
    delay_before_image_max: int
    listing_retries: int
    note_retries: int
    image_retries: int
    retry_delay_min: int
    retry_delay_max: int
    max_consecutive_timeouts: int
    timeout_cooldown_hours: int
    cooldown_403_hours: int
    cooldown_429_hours: int
    cooldown_5xx_hours: int
    no_internet_cooldown_minutes: int
    respect_retry_after: bool

    def __post_init__(self):
        self.max_notes_per_cycle = max(1, int(self.max_notes_per_cycle))
        self.listing_timeout = max(1, int(self.listing_timeout))
        self.note_timeout = max(1, int(self.note_timeout))
        self.image_timeout = max(1, int(self.image_timeout))
        self.listing_retries = max(1, int(self.listing_retries))
        self.note_retries = max(1, int(self.note_retries))
        self.image_retries = max(1, int(self.image_retries))
        self.retry_delay_min, self.retry_delay_max = _normalize_window(
            self.retry_delay_min,
            self.retry_delay_max,
        )
        self.delay_before_first_note_min, self.delay_before_first_note_max = _normalize_window(
            self.delay_before_first_note_min,
            self.delay_before_first_note_max,
        )
        self.delay_between_notes_min, self.delay_between_notes_max = _normalize_window(
            self.delay_between_notes_min,
            self.delay_between_notes_max,
        )
        self.delay_before_image_min, self.delay_before_image_max = _normalize_window(
            self.delay_before_image_min,
            self.delay_before_image_max,
        )
        self.max_consecutive_timeouts = max(1, int(self.max_consecutive_timeouts))
        self.timeout_cooldown_hours = max(1, int(self.timeout_cooldown_hours))
        self.cooldown_403_hours = max(1, int(self.cooldown_403_hours))
        self.cooldown_429_hours = max(1, int(self.cooldown_429_hours))
        self.cooldown_5xx_hours = max(1, int(self.cooldown_5xx_hours))
        self.no_internet_cooldown_minutes = max(1, int(self.no_internet_cooldown_minutes))


def load_config():
    return SaltaGobConfig(
        enabled=_env_bool("SALTAGOB_SCRAPER_ENABLED", False),
        user_agent=os.getenv("SALTAGOB_USER_AGENT", DEFAULT_USER_AGENT).strip() or DEFAULT_USER_AGENT,
        max_notes_per_cycle=_env_int("SALTAGOB_MAX_NOTES_PER_CYCLE", 5),
        download_main_image=_env_bool("SALTAGOB_DOWNLOAD_MAIN_IMAGE", True),
        download_secondary_images=_env_bool("SALTAGOB_DOWNLOAD_SECONDARY_IMAGES", False),
        listing_timeout=_env_int("SALTAGOB_LISTING_TIMEOUT", 20),
        note_timeout=_env_int("SALTAGOB_NOTE_TIMEOUT", 20),
        image_timeout=_env_int("SALTAGOB_IMAGE_TIMEOUT", 20),
        delay_before_first_note_min=_env_int("SALTAGOB_DELAY_BEFORE_FIRST_NOTE_MIN", 8),
        delay_before_first_note_max=_env_int("SALTAGOB_DELAY_BEFORE_FIRST_NOTE_MAX", 20),
        delay_between_notes_min=_env_int("SALTAGOB_DELAY_BETWEEN_NOTES_MIN", 25),
        delay_between_notes_max=_env_int("SALTAGOB_DELAY_BETWEEN_NOTES_MAX", 45),
        delay_before_image_min=_env_int("SALTAGOB_DELAY_BEFORE_IMAGE_MIN", 3),
        delay_before_image_max=_env_int("SALTAGOB_DELAY_BEFORE_IMAGE_MAX", 10),
        listing_retries=_env_int("SALTAGOB_LISTING_RETRIES", 2),
        note_retries=_env_int("SALTAGOB_NOTE_RETRIES", 2),
        image_retries=_env_int("SALTAGOB_IMAGE_RETRIES", 2),
        retry_delay_min=_env_int("SALTAGOB_RETRY_DELAY_MIN", 30),
        retry_delay_max=_env_int("SALTAGOB_RETRY_DELAY_MAX", 90),
        max_consecutive_timeouts=_env_int("SALTAGOB_MAX_CONSECUTIVE_TIMEOUTS", 2),
        timeout_cooldown_hours=_env_int("SALTAGOB_TIMEOUT_COOLDOWN_HOURS", 4),
        cooldown_403_hours=_env_int("SALTAGOB_403_COOLDOWN_HOURS", 12),
        cooldown_429_hours=_env_int("SALTAGOB_429_DEFAULT_COOLDOWN_HOURS", 12),
        cooldown_5xx_hours=_env_int("SALTAGOB_5XX_COOLDOWN_HOURS", 2),
        no_internet_cooldown_minutes=_env_int("SALTAGOB_NO_INTERNET_COOLDOWN_MINUTES", 30),
        respect_retry_after=_env_bool("SALTAGOB_RESPECT_RETRY_AFTER", True),
    )


def build_session(config):
    session = requests.Session()
    session.trust_env = False
    session.headers.update(
        {
            "User-Agent": config.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*,*/*;q=0.8",
            "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
            "Connection": "keep-alive",
        }
    )
    return session


def sleep_random(label, min_seconds, max_seconds):
    min_seconds, max_seconds = _normalize_window(min_seconds, max_seconds)
    seconds = random.uniform(min_seconds, max_seconds)
    print(f"[INFO][SG] Sleep {seconds:.2f}s | {label}")
    time.sleep(seconds)
    return seconds


def new_request_metrics():
    return {
        "request_count": 0,
        "timeouts": 0,
        "connection_errors": 0,
        "no_internet_count": 0,
        "http_403": 0,
        "http_429": 0,
        "http_5xx": 0,
    }


def merge_metrics(target, source):
    for key in new_request_metrics():
        target[key] = int(target.get(key, 0)) + int(source.get(key, 0))
    return target


def base_request_result(status, *, ok=False, error=None, http_status=None, duration_seconds=0.0, **extra):
    result = {
        "ok": ok,
        "status": status,
        "http_status": http_status,
        "error": error,
        "duration_seconds": round(float(duration_seconds), 3),
    }
    result.update(new_request_metrics())
    result.update(extra)
    return result


def request_with_retries(
    session,
    url,
    *,
    timeout,
    retries,
    config,
    stage_label,
    allow_redirects=True,
):
    started = time.perf_counter()
    metrics = new_request_metrics()
    last_error = None
    last_status = "REQUEST_ERROR"
    response = None

    for attempt in range(1, max(1, retries) + 1):
        metrics["request_count"] += 1
        try:
            response = session.get(
                url,
                timeout=timeout,
                allow_redirects=allow_redirects,
            )
        except requests.Timeout as exc:
            metrics["timeouts"] += 1
            last_error = str(exc)
            internet_ok = general_internet_healthcheck(session, config)
            if not internet_ok["ok"]:
                metrics["no_internet_count"] += 1
                return base_request_result(
                    "NO_INTERNET",
                    error=last_error,
                    duration_seconds=time.perf_counter() - started,
                    healthcheck=internet_ok,
                    **metrics,
                )

            last_status = "TIMEOUT"
            if attempt < retries:
                print(
                    f"[WARN][SG] {stage_label}: timeout en intento "
                    f"{attempt}/{retries}: {exc}"
                )
                sleep_random(
                    f"{stage_label} retry after timeout",
                    config.retry_delay_min,
                    config.retry_delay_max,
                )
                continue

            return base_request_result(
                "TIMEOUT",
                error=last_error,
                duration_seconds=time.perf_counter() - started,
                **metrics,
            )
        except requests.ConnectionError as exc:
            metrics["connection_errors"] += 1
            last_error = str(exc)
            internet_ok = general_internet_healthcheck(session, config)
            if not internet_ok["ok"]:
                metrics["no_internet_count"] += 1
                return base_request_result(
                    "NO_INTERNET",
                    error=last_error,
                    duration_seconds=time.perf_counter() - started,
                    healthcheck=internet_ok,
                    **metrics,
                )

            last_status = "CONNECTION_ERROR"
            if attempt < retries:
                print(
                    f"[WARN][SG] {stage_label}: connection error en intento "
                    f"{attempt}/{retries}: {exc}"
                )
                sleep_random(
                    f"{stage_label} retry after connection error",
                    config.retry_delay_min,
                    config.retry_delay_max,
                )
                continue

            return base_request_result(
                "CONNECTION_ERROR",
                error=last_error,
                duration_seconds=time.perf_counter() - started,
                **metrics,
            )
        except requests.RequestException as exc:
            last_status = "REQUEST_ERROR"
            last_error = str(exc)
            if attempt < retries:
                print(
                    f"[WARN][SG] {stage_label}: request error en intento "
                    f"{attempt}/{retries}: {exc}"
                )
                sleep_random(
                    f"{stage_label} retry after request error",
                    config.retry_delay_min,
                    config.retry_delay_max,
                )
                continue

            return base_request_result(
                "REQUEST_ERROR",
                error=last_error,
                duration_seconds=time.perf_counter() - started,
                **metrics,
            )

        http_status = int(response.status_code)

        if 200 <= http_status < 300:
            return base_request_result(
                "OK",
                ok=True,
                http_status=http_status,
                duration_seconds=time.perf_counter() - started,
                response=response,
                final_url=response.url or url,
                **metrics,
            )

        if http_status == 403:
            metrics["http_403"] += 1
            return base_request_result(
                "HTTP_403",
                http_status=http_status,
                error=f"HTTP {http_status}",
                duration_seconds=time.perf_counter() - started,
                response=response,
                final_url=response.url or url,
                **metrics,
            )

        if http_status == 429:
            metrics["http_429"] += 1
            retry_after_value = response.headers.get("Retry-After")
            retry_after_seconds = None
            if config.respect_retry_after:
                retry_after_seconds = parse_retry_after(retry_after_value)
            return base_request_result(
                "HTTP_429",
                http_status=http_status,
                error=f"HTTP {http_status}",
                duration_seconds=time.perf_counter() - started,
                response=response,
                retry_after_seconds=retry_after_seconds,
                retry_after_raw=retry_after_value,
                final_url=response.url or url,
                **metrics,
            )

        if 500 <= http_status < 600:
            metrics["http_5xx"] += 1
            last_status = "HTTP_5XX"
            last_error = f"HTTP {http_status}"
            if attempt < retries:
                print(
                    f"[WARN][SG] {stage_label}: HTTP {http_status} en intento "
                    f"{attempt}/{retries}."
                )
                sleep_random(
                    f"{stage_label} retry after HTTP {http_status}",
                    config.retry_delay_min,
                    config.retry_delay_max,
                )
                continue

            return base_request_result(
                "HTTP_5XX",
                http_status=http_status,
                error=last_error,
                duration_seconds=time.perf_counter() - started,
                response=response,
                final_url=response.url or url,
                **metrics,
            )

        return base_request_result(
            "REQUEST_ERROR",
            http_status=http_status,
            error=f"HTTP {http_status}",
            duration_seconds=time.perf_counter() - started,
            response=response,
            final_url=response.url or url,
            **metrics,
        )

    return base_request_result(
        last_status,
        error=last_error,
        duration_seconds=time.perf_counter() - started,
        response=response,
        final_url=(response.url if response else url),
        **metrics,
    )


def general_internet_healthcheck(session, config):
    try:
        response = session.get(
            GENERAL_INTERNET_CHECK_URL,
            timeout=min(10, max(3, config.listing_timeout)),
            allow_redirects=False,
        )
        return {
            "ok": True,
            "status_code": response.status_code,
            "error": None,
        }
    except requests.RequestException as exc:
        return {
            "ok": False,
            "status_code": None,
            "error": str(exc),
        }


def parse_retry_after(value, now=None):
    raw = str(value or "").strip()
    if not raw:
        return None

    if raw.isdigit():
        return max(0, int(raw))

    now = now or datetime.now(timezone.utc)
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None

    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    seconds = int((parsed.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds())
    return max(0, seconds)


def utcnow():
    return datetime.now(timezone.utc)


def isoformat(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def parse_timestamp(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def empty_circuit_breaker_state():
    return {
        "blocked_until": None,
        "reason": None,
        "consecutive_timeouts": 0,
        "last_status": None,
        "last_error": None,
        "updated_at": None,
    }


def load_circuit_breaker(path):
    state = load_json(path, default=empty_circuit_breaker_state())
    normalized = empty_circuit_breaker_state()
    normalized.update(state or {})
    try:
        normalized["consecutive_timeouts"] = int(normalized.get("consecutive_timeouts") or 0)
    except (TypeError, ValueError):
        normalized["consecutive_timeouts"] = 0
    return normalized


def save_circuit_breaker(path, state):
    normalized = empty_circuit_breaker_state()
    normalized.update(state or {})
    normalized["updated_at"] = isoformat(utcnow())
    save_json(path, normalized)
    return normalized


def is_cooldown_active(state, now=None):
    blocked_until = parse_timestamp((state or {}).get("blocked_until"))
    if not blocked_until:
        return False, None
    now = now or utcnow()
    if blocked_until > now:
        return True, blocked_until
    return False, blocked_until


def set_cooldown(state, *, reason, blocked_until, last_status, last_error=None, consecutive_timeouts=None):
    updated = empty_circuit_breaker_state()
    updated.update(state or {})
    updated["blocked_until"] = isoformat(blocked_until)
    updated["reason"] = reason
    updated["last_status"] = last_status
    updated["last_error"] = last_error
    if consecutive_timeouts is not None:
        updated["consecutive_timeouts"] = int(consecutive_timeouts)
    return updated


def clear_cooldown(state, *, last_status, last_error=None):
    updated = empty_circuit_breaker_state()
    updated.update(state or {})
    updated["blocked_until"] = None
    updated["reason"] = None
    updated["consecutive_timeouts"] = 0
    updated["last_status"] = last_status
    updated["last_error"] = last_error
    return updated


def increment_consecutive_timeouts(state, *, last_status, last_error=None):
    updated = empty_circuit_breaker_state()
    updated.update(state or {})
    updated["consecutive_timeouts"] = int(updated.get("consecutive_timeouts") or 0) + 1
    updated["last_status"] = last_status
    updated["last_error"] = last_error
    updated["blocked_until"] = None
    updated["reason"] = None
    return updated


def append_metrics(path, metrics):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    # TODO: future: build hourly/daily report from saltagob_metrics.jsonl
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(metrics, ensure_ascii=False) + "\n")


def cooldown_from_hours(hours):
    return utcnow() + timedelta(hours=max(1, int(hours)))


def cooldown_from_minutes(minutes):
    return utcnow() + timedelta(minutes=max(1, int(minutes)))


def _env_bool(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        print(f"[WARN][SG] Valor invalido en {name}={raw!r}. Se usa {default}.")
        return default


def _normalize_window(min_seconds, max_seconds):
    low = max(0, int(min_seconds))
    high = max(0, int(max_seconds))
    if low > high:
        low, high = high, low
    return low, high
