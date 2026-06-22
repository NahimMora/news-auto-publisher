import os
from datetime import datetime, timedelta

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv()

from scraping.saltaGob.links_scraper import scrap_links_with_status
from scraping.saltaGob.noticia_scraper import scrap_noticia_with_status
from scraping.saltaGob.runtime import (
    append_metrics,
    build_session,
    clear_cooldown,
    cooldown_from_hours,
    cooldown_from_minutes,
    increment_consecutive_timeouts,
    is_cooldown_active,
    isoformat,
    load_circuit_breaker,
    load_config,
    merge_metrics,
    save_circuit_breaker,
    set_cooldown,
    sleep_random,
    utcnow,
)
from utils.file_manager import load_json, save_json
from utils.news_filters import (
    build_filtered_news_url_set,
    find_blocked_body_keywords,
    load_blocked_body_keywords,
    load_filtered_news_registry,
    register_filtered_news,
)
from utils.url_normalization import canonicalize_url_for_key


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_PATH = os.path.join(BASE_DIR, "data")
FOTOS_PATH = os.path.join(BASE_PATH, "FotosHs")
HISTORICO_PATH = os.path.join(BASE_PATH, "noticias_ejecutadas_sg.json")
METRICS_PATH = os.path.join(BASE_PATH, "saltagob_metrics.jsonl")
CIRCUIT_BREAKER_PATH = os.path.join(BASE_PATH, "saltagob_circuit_breaker.json")

os.makedirs(BASE_PATH, exist_ok=True)
os.makedirs(FOTOS_PATH, exist_ok=True)


def _make_news_key(noticia):
    for field in ("canonical_url", "url", "link"):
        value = canonicalize_url_for_key(noticia.get(field))
        if value:
            return value
    return None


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


def _is_placeholder_title(value):
    normalized = " ".join(str(value or "").strip().lower().split())
    return normalized in {"sin titulo", "sin título"}


def _new_metrics(config):
    return {
        "started_at": isoformat(utcnow()),
        "finished_at": None,
        "duration_seconds": 0.0,
        "status": "STARTED",
        "links_found": 0,
        "new_links_found": 0,
        "max_notes_per_cycle": config.max_notes_per_cycle,
        "notes_attempted": 0,
        "notes_success": 0,
        "notes_failed": 0,
        "images_attempted": 0,
        "images_success": 0,
        "images_failed": 0,
        "request_count": 0,
        "timeouts": 0,
        "connection_errors": 0,
        "no_internet_count": 0,
        "http_403": 0,
        "http_429": 0,
        "http_5xx": 0,
        "cooldown_triggered": False,
        "cooldown_until": None,
        "reason": None,
    }


def _finalize_metrics(metrics, started_at, *, status, reason=None, cooldown_state=None, cooldown_triggered=False):
    finished_at = utcnow()
    metrics["finished_at"] = isoformat(finished_at)
    metrics["duration_seconds"] = round((finished_at - started_at).total_seconds(), 3)
    metrics["status"] = status
    metrics["reason"] = reason
    metrics["cooldown_triggered"] = bool(cooldown_triggered)
    if cooldown_state:
        metrics["cooldown_until"] = cooldown_state.get("blocked_until")
    return metrics


def _log_cycle_summary(metrics):
    print(
        "[INFO][SG] Resumen ciclo | "
        f"status={metrics['status']} "
        f"links_found={metrics['links_found']} "
        f"new_links_found={metrics['new_links_found']} "
        f"notes_attempted={metrics['notes_attempted']} "
        f"notes_success={metrics['notes_success']} "
        f"notes_failed={metrics['notes_failed']} "
        f"images_attempted={metrics['images_attempted']} "
        f"images_success={metrics['images_success']} "
        f"images_failed={metrics['images_failed']} "
        f"request_count={metrics['request_count']} "
        f"timeouts={metrics['timeouts']} "
        f"connection_errors={metrics['connection_errors']} "
        f"no_internet_count={metrics['no_internet_count']} "
        f"http_403={metrics['http_403']} "
        f"http_429={metrics['http_429']} "
        f"http_5xx={metrics['http_5xx']} "
        f"cooldown_until={metrics['cooldown_until']} "
        f"reason={metrics['reason']}"
    )


def _persist_and_finish(metrics, started_at, *, status, reason=None, cooldown_state=None, cooldown_triggered=False):
    _finalize_metrics(
        metrics,
        started_at,
        status=status,
        reason=reason,
        cooldown_state=cooldown_state,
        cooldown_triggered=cooldown_triggered,
    )
    append_metrics(METRICS_PATH, metrics)
    _log_cycle_summary(metrics)
    return 0


def _handle_request_outcome(circuit_state, result, config):
    status = result.get("status")
    error = result.get("error")

    if status == "TIMEOUT":
        updated = increment_consecutive_timeouts(
            circuit_state,
            last_status=status,
            last_error=error,
        )
        if updated["consecutive_timeouts"] >= config.max_consecutive_timeouts:
            blocked_until = cooldown_from_hours(config.timeout_cooldown_hours)
            updated = set_cooldown(
                updated,
                reason="TIMEOUT_THRESHOLD",
                blocked_until=blocked_until,
                last_status=status,
                last_error=error,
                consecutive_timeouts=updated["consecutive_timeouts"],
            )
            print(
                "[WARN][SG] Circuit breaker activado por timeouts consecutivos. "
                f"Cooldown hasta {updated['blocked_until']}."
            )
            return updated, True
        print(
            "[WARN][SG] Timeout contra SaltaGob. "
            f"Consecutivos={updated['consecutive_timeouts']}/{config.max_consecutive_timeouts}."
        )
        return updated, False

    if status == "HTTP_403":
        updated = set_cooldown(
            circuit_state,
            reason="HTTP_403",
            blocked_until=cooldown_from_hours(config.cooldown_403_hours),
            last_status=status,
            last_error=error,
            consecutive_timeouts=0,
        )
        print(f"[WARN][SG] Circuit breaker activado por HTTP 403. Cooldown hasta {updated['blocked_until']}.")
        return updated, True

    if status == "HTTP_429":
        retry_after_seconds = result.get("retry_after_seconds")
        blocked_until = None
        if config.respect_retry_after and retry_after_seconds is not None:
            blocked_until = utcnow() + timedelta(seconds=max(0, int(retry_after_seconds)))
            print(
                "[WARN][SG] HTTP 429 detectado. Se respeta Retry-After "
                f"({retry_after_seconds}s) hasta {isoformat(blocked_until)}."
            )
        else:
            blocked_until = cooldown_from_hours(config.cooldown_429_hours)
            print(
                "[WARN][SG] HTTP 429 detectado sin Retry-After valido. "
                f"Cooldown por default hasta {isoformat(blocked_until)}."
            )

        updated = set_cooldown(
            circuit_state,
            reason="HTTP_429",
            blocked_until=blocked_until,
            last_status=status,
            last_error=error,
            consecutive_timeouts=0,
        )
        return updated, True

    if status == "HTTP_5XX":
        updated = set_cooldown(
            circuit_state,
            reason="HTTP_5XX",
            blocked_until=cooldown_from_hours(config.cooldown_5xx_hours),
            last_status=status,
            last_error=error,
            consecutive_timeouts=0,
        )
        print(f"[WARN][SG] Circuit breaker activado por HTTP 5xx. Cooldown hasta {updated['blocked_until']}.")
        return updated, True

    if status == "NO_INTERNET":
        updated = set_cooldown(
            circuit_state,
            reason="NO_INTERNET",
            blocked_until=cooldown_from_minutes(config.no_internet_cooldown_minutes),
            last_status=status,
            last_error=error,
            consecutive_timeouts=0,
        )
        print(
            "[WARN][SG] Sin internet general. "
            f"Cooldown corto hasta {updated['blocked_until']}."
        )
        return updated, True

    updated = clear_cooldown(
        circuit_state,
        last_status=status or "REQUEST_ERROR",
        last_error=error,
    )
    return updated, False


def _mark_success(circuit_state, *, status="OK"):
    return clear_cooldown(circuit_state, last_status=status, last_error=None)


def _build_pending_links(links, known_keys):
    pending = []
    seen = set()
    for link in links:
        key = _make_news_key({"url": link})
        if not key or key in known_keys or key in seen:
            continue
        seen.add(key)
        pending.append(link)
    return pending


def _save_new_news(nuevas_noticias_sg):
    ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
    archivo_nuevas_sg = os.path.join(BASE_PATH, f"nuevas_noticias_sg_{ahora}.json")
    save_json(archivo_nuevas_sg, nuevas_noticias_sg)
    print(f"[INFO][SG] Guardadas {len(nuevas_noticias_sg)} nuevas noticias en {archivo_nuevas_sg}")


def main():
    config = load_config()
    started_at = utcnow()
    metrics = _new_metrics(config)

    if not config.enabled:
        print(
            "[INFO][SG] Scraper de Salta Gobierno desactivado. "
            "Para reactivarlo, definir SALTAGOB_SCRAPER_ENABLED=1."
        )
        return _persist_and_finish(
            metrics,
            started_at,
            status="DISABLED",
            reason="SALTAGOB_SCRAPER_ENABLED!=1",
        )

    if config.download_secondary_images:
        print(
            "[WARN][SG] SALTAGOB_DOWNLOAD_SECONDARY_IMAGES esta activo, "
            "pero SaltaGob sigue limitado a solo imagen principal."
        )

    circuit_state = load_circuit_breaker(CIRCUIT_BREAKER_PATH)
    cooldown_active, blocked_until = is_cooldown_active(circuit_state)
    if cooldown_active:
        print(
            "[WARN][SG] COOLDOWN_ACTIVE. "
            f"Se omite SaltaGob hasta {isoformat(blocked_until)} | "
            f"reason={circuit_state.get('reason')}"
        )
        return _persist_and_finish(
            metrics,
            started_at,
            status="COOLDOWN_ACTIVE",
            reason=circuit_state.get("reason"),
            cooldown_state=circuit_state,
            cooldown_triggered=True,
        )
    if circuit_state.get("blocked_until"):
        circuit_state = clear_cooldown(
            circuit_state,
            last_status=circuit_state.get("last_status") or "COOLDOWN_EXPIRED",
            last_error=circuit_state.get("last_error"),
        )
        save_circuit_breaker(CIRCUIT_BREAKER_PATH, circuit_state)

    noticias_ejecutadas_sg = load_json(HISTORICO_PATH, default=[])
    noticias_ejecutadas_sg = _dedupe_historico(noticias_ejecutadas_sg)
    urls_ejecutadas_sg = {
        key for key in (_make_news_key(noticia) for noticia in noticias_ejecutadas_sg) if key
    }
    blocked_body_keywords = load_blocked_body_keywords()
    filtered_keys = build_filtered_news_url_set(load_filtered_news_registry())
    known_keys = urls_ejecutadas_sg | filtered_keys

    session = build_session(config)

    print("[INFO][SG] Obteniendo links de SaltaGob...")
    listing_result = scrap_links_with_status(session=session, config=config)
    merge_metrics(metrics, listing_result)
    print(
        "[INFO][SG] Resultado listado | "
        f"status={listing_result['status']} "
        f"http_status={listing_result.get('http_status')} "
        f"request_count={listing_result.get('request_count', 0)} "
        f"duration={listing_result.get('duration_seconds', 0.0)}s"
    )

    if not listing_result.get("ok"):
        circuit_state, cooldown_triggered = _handle_request_outcome(circuit_state, listing_result, config)
        save_circuit_breaker(CIRCUIT_BREAKER_PATH, circuit_state)
        reason = listing_result.get("error") or listing_result.get("status")
        if listing_result.get("status") == "NO_INTERNET":
            print("[WARN][SG] El listado no se pudo consultar por falta de internet general.")
        else:
            print(
                "[WARN][SG] El listado no se pudo consultar. "
                f"status={listing_result.get('status')} error={listing_result.get('error')}"
            )
        return _persist_and_finish(
            metrics,
            started_at,
            status=listing_result.get("status") or "LISTING_ERROR",
            reason=reason,
            cooldown_state=circuit_state,
            cooldown_triggered=cooldown_triggered,
        )

    circuit_state = _mark_success(circuit_state, status=listing_result.get("status") or "OK")
    save_circuit_breaker(CIRCUIT_BREAKER_PATH, circuit_state)

    links = listing_result.get("links") or []
    metrics["links_found"] = len(links)
    print(f"[INFO][SG] Links encontrados: {len(links)}")

    if listing_result.get("status") == "OK_EMPTY":
        print("[INFO][SG] SaltaGob respondio OK pero sin links nuevos en el listado.")
        return _persist_and_finish(
            metrics,
            started_at,
            status="OK_EMPTY",
            reason="LISTING_OK_EMPTY",
            cooldown_state=circuit_state,
        )

    links_pendientes = _build_pending_links(links, known_keys)
    metrics["new_links_found"] = len(links_pendientes)
    print(f"[INFO][SG] Links nuevos detectados: {len(links_pendientes)}")

    if not links_pendientes:
        print("[INFO][SG] No hay links nuevos para procesar.")
        return _persist_and_finish(
            metrics,
            started_at,
            status="OK_NO_NEW",
            reason="NO_NEW_LINKS",
            cooldown_state=circuit_state,
        )

    links_a_procesar = links_pendientes[: config.max_notes_per_cycle]
    print(
        "[INFO][SG] Notas a procesar en este ciclo: "
        f"{len(links_a_procesar)} de {len(links_pendientes)} "
        f"(limite={config.max_notes_per_cycle})"
    )

    if links_a_procesar:
        sleep_random(
            "before first note",
            config.delay_before_first_note_min,
            config.delay_before_first_note_max,
        )

    nuevas_noticias_sg = []
    for index, link in enumerate(links_a_procesar, start=1):
        if index > 1:
            sleep_random(
                f"between notes | next={index}/{len(links_a_procesar)}",
                config.delay_between_notes_min,
                config.delay_between_notes_max,
            )

        print(f"[INFO][SG] Procesando nota {index}/{len(links_a_procesar)} | {link}")
        metrics["notes_attempted"] += 1

        note_result = scrap_noticia_with_status(
            link,
            FOTOS_PATH,
            session=session,
            config=config,
        )
        merge_metrics(metrics, note_result)
        metrics["images_attempted"] += int(note_result.get("images_attempted", 0))
        metrics["images_success"] += int(note_result.get("images_success", 0))
        metrics["images_failed"] += int(note_result.get("images_failed", 0))

        if not note_result.get("ok"):
            metrics["notes_failed"] += 1
            print(
                "[WARN][SG] Fallo nota. "
                f"status={note_result.get('status')} "
                f"http_status={note_result.get('http_status')} "
                f"error={note_result.get('error')}"
            )
            circuit_state, cooldown_triggered = _handle_request_outcome(circuit_state, note_result, config)
            save_circuit_breaker(CIRCUIT_BREAKER_PATH, circuit_state)
            if cooldown_triggered:
                return _persist_and_finish(
                    metrics,
                    started_at,
                    status=note_result.get("status") or "NOTE_ERROR",
                    reason=note_result.get("error") or note_result.get("status"),
                    cooldown_state=circuit_state,
                    cooldown_triggered=True,
                )
            continue

        metrics["notes_success"] += 1
        circuit_state = _mark_success(circuit_state, status="OK")
        save_circuit_breaker(CIRCUIT_BREAKER_PATH, circuit_state)

        noticia = note_result.get("noticia") or {}
        news_key = _make_news_key(noticia) or _make_news_key({"url": link})
        titulo = (noticia.get("titulo") or "").strip()
        if not titulo or not news_key:
            print(f"[WARN][SG] Nota omitida por datos incompletos: {link}")
            continue
        if _is_placeholder_title(titulo):
            print(f"[WARN][SG] Nota omitida por titulo placeholder: {link}")
            continue
        if news_key in known_keys:
            print(f"[INFO][SG] Nota ya conocida tras canonicalizacion: {news_key}")
            continue

        matched_keywords = find_blocked_body_keywords(noticia, blocked_body_keywords)
        if matched_keywords:
            register_filtered_news(
                noticia,
                matched_keywords,
                stage="scrape_sg",
                source="salta_gob",
            )
            filtered_keys.add(news_key)
            known_keys.add(news_key)
            print(
                f"[FILTER][SG] Noticia omitida por keyword en cuerpo: {titulo} | "
                f"{', '.join(matched_keywords)}"
            )
            continue

        noticia["canonical_url"] = news_key
        nuevas_noticias_sg.append(noticia)
        noticias_ejecutadas_sg.append(noticia)
        urls_ejecutadas_sg.add(news_key)
        known_keys.add(news_key)

    save_json(HISTORICO_PATH, noticias_ejecutadas_sg)

    if nuevas_noticias_sg:
        final_status = "OK" if metrics["notes_failed"] == 0 else "PARTIAL_SUCCESS"
        final_reason = f"NEW_NEWS={len(nuevas_noticias_sg)}"
        if metrics["notes_failed"]:
            final_reason = f"{final_reason};NOTES_FAILED={metrics['notes_failed']}"
        _save_new_news(nuevas_noticias_sg)
        return _persist_and_finish(
            metrics,
            started_at,
            status=final_status,
            reason=final_reason,
            cooldown_state=circuit_state,
        )

    print("[INFO][SG] No hay nuevas noticias guardadas en este ciclo.")
    final_status = "OK_NO_NEW"
    final_reason = "NO_NEW_SAVED_NEWS"
    if metrics["notes_failed"] and metrics["notes_success"]:
        final_status = "PARTIAL_SUCCESS"
        final_reason = f"NO_NEW_SAVED_NEWS;NOTES_FAILED={metrics['notes_failed']}"
    elif metrics["notes_failed"]:
        final_status = "NOTE_ERRORS"
        final_reason = f"NOTES_FAILED={metrics['notes_failed']}"
    return _persist_and_finish(
        metrics,
        started_at,
        status=final_status,
        reason=final_reason,
        cooldown_state=circuit_state,
    )


if __name__ == "__main__":
    raise SystemExit(main())
