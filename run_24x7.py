import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

from utils.runtime_supervisor import (
    heartbeat,
    mark_clean_stop,
    mark_cycle_end,
    mark_cycle_start,
    register_start,
)
from utils.logging_setup import configure_logger


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

STATE_PATH = os.path.join(DATA_DIR, "runtime_24x7_state.json")
LOG_PATH = os.path.join(LOG_DIR, "run_24x7.log")
INTERVAL_SECONDS = int(os.getenv("PIPELINE_24X7_INTERVAL_SECONDS", "3600"))
HEARTBEAT_SECONDS = int(os.getenv("PIPELINE_24X7_HEARTBEAT_SECONDS", "30"))
STALE_SECONDS = int(os.getenv("PIPELINE_24X7_STALE_SECONDS", "900"))

SCRIPTS = [
    {
        "id": "scrape",
        "label": "Scrapear datos",
        "script": os.path.join(BASE_DIR, "run_all.py"),
        "args": [],
    },
    {
        "id": "web",
        "label": "Publicar sitio web",
        "script": os.path.join(BASE_DIR, "pipeline", "publish_web.py"),
        "args": [],
    },
    {
        "id": "instagram",
        "label": "Subir a Instagram",
        "script": os.path.join(BASE_DIR, "meta", "run_ig.py"),
        "args": [],
    },
    {
        "id": "facebook",
        "label": "Subir a Facebook",
        "script": os.path.join(BASE_DIR, "meta", "run_fb.py"),
        "args": [],
    },
    {
        "id": "wpp",
        "label": "Enviar WhatsApp",
        "script": os.path.join(BASE_DIR, "meta", "run_wpp_x.py"),
        "args": [],
    },
    {
        "id": "x",
        "label": "Publicar en X",
        "script": os.path.join(BASE_DIR, "meta", "run_x.py"),
        "args": [],
    },
]

logger = configure_logger(__name__, LOG_PATH, backup_count=5, stream=sys.stdout)


def _heartbeat_loop(stop_event, current_script_ref):
    while not stop_event.wait(HEARTBEAT_SECONDS):
        heartbeat(STATE_PATH, current_script=current_script_ref.get("value"))


def _script_env():
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_script(script, current_script_ref):
    path = script["script"]
    label = script["label"]
    args = script.get("args") or []
    current_script_ref["value"] = script["id"]
    heartbeat(STATE_PATH, current_script=current_script_ref["value"])

    if not os.path.exists(path):
        logger.error("No se encontro %s", path)
        current_script_ref["value"] = None
        heartbeat(STATE_PATH, current_script=None)
        return False, {"script": script["id"], "label": label, "ok": False, "reason": "missing"}

    cmd = [sys.executable, "-u", path] + args
    logger.info("=" * 70)
    logger.info("Iniciando %s", label)
    logger.info("=" * 70)

    started_at = int(time.time())
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=os.path.dirname(path),
            env=_script_env(),
        )
    except Exception as exc:
        logger.exception("No se pudo iniciar %s: %s", label, exc)
        current_script_ref["value"] = None
        heartbeat(STATE_PATH, current_script=None)
        return False, {"script": script["id"], "label": label, "ok": False, "reason": str(exc)}

    try:
        if process.stdout:
            for raw_line in process.stdout:
                line = raw_line.rstrip()
                if line:
                    logger.info("[%s] %s", label, line)
    finally:
        if process.stdout:
            process.stdout.close()

    return_code = process.wait()
    finished_at = int(time.time())
    ok = return_code == 0

    if ok:
        logger.info("%s finalizo OK", label)
    else:
        logger.error("%s finalizo con codigo %s", label, return_code)

    current_script_ref["value"] = None
    heartbeat(STATE_PATH, current_script=None)
    return ok, {
        "script": script["id"],
        "label": label,
        "ok": ok,
        "return_code": return_code,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def run_cycle(current_script_ref):
    cycle_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    cycle_started = time.time()
    mark_cycle_start(STATE_PATH, cycle_id)
    logger.info("Ciclo %s iniciado", cycle_id)

    results = []
    success_count = 0
    total_count = len(SCRIPTS)

    for script in SCRIPTS:
        ok, result = run_script(script, current_script_ref)
        results.append(result)
        if ok:
            success_count += 1
        time.sleep(1)

    mark_cycle_end(STATE_PATH, cycle_id, success_count, total_count, results)
    logger.info(
        "Ciclo %s finalizado: %s/%s scripts OK",
        cycle_id,
        success_count,
        total_count,
    )
    return cycle_started


def main():
    startup = register_start(STATE_PATH, INTERVAL_SECONDS, stale_after_seconds=STALE_SECONDS)
    if startup["already_running"]:
        logger.error(
            "Ya existe un supervisor 24x7 activo. Ultimo heartbeat: %s",
            startup["previous_heartbeat"],
        )
        return 1

    if startup["recovering"]:
        logger.warning(
            "Se detecto un cierre inesperado previo. Se reanuda el pipeline con los checkpoints persistidos."
        )
    else:
        logger.info("Inicio limpio del supervisor 24x7.")

    stop_event = threading.Event()
    current_script_ref = {"value": None}
    hb_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(stop_event, current_script_ref),
        daemon=True,
    )
    hb_thread.start()
    clean_stop = False

    try:
        while True:
            cycle_started = run_cycle(current_script_ref)
            next_run_at = cycle_started + INTERVAL_SECONDS
            logger.info(
                "Proximo ciclo programado para %s",
                datetime.fromtimestamp(next_run_at).strftime("%Y-%m-%d %H:%M:%S"),
            )

            while True:
                remaining = next_run_at - time.time()
                if remaining <= 0:
                    break
                time.sleep(min(HEARTBEAT_SECONDS, max(1, remaining)))

    except KeyboardInterrupt:
        logger.info("Supervisor 24x7 detenido por el usuario.")
        clean_stop = True
        return 0
    except Exception:
        logger.exception("Supervisor 24x7 finalizo por un error inesperado.")
        return 1
    finally:
        stop_event.set()
        hb_thread.join(timeout=5)
        if clean_stop:
            mark_clean_stop(STATE_PATH)


if __name__ == "__main__":
    raise SystemExit(main())
