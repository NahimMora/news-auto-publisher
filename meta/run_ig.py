import os
import subprocess
import sys
import time
import logging

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.logging_setup import configure_logger

# ------------------------------------------
# RUTAS RELATIVAS
# ------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))        # /meta/
BASE_DIR = os.path.dirname(SCRIPT_DIR)                         # /Scrapping_HolaSalta/
OPENIA_DIR = os.path.join(BASE_DIR, "openIA")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

LOG_PATH = os.path.join(LOG_DIR, "run_ig.log")
logger = configure_logger(__name__, LOG_PATH, backup_count=5, stream=sys.stdout)

# ------------------------------------------
# SCRIPTS A EJECUTAR
# ------------------------------------------
SCRIPTS = [
    os.path.join(SCRIPT_DIR, "instagram_formatter.py"),
    os.path.join(OPENIA_DIR, "rewrite_emojis_news.py"),
    os.path.join(SCRIPT_DIR, "ig_client.py"),
    os.path.join(SCRIPT_DIR, "instagram_cleanner.py"),
]

RETRY_COUNT = int(os.getenv("RUN_IG_RETRY_COUNT", "3"))
RETRY_SLEEP = int(os.getenv("RUN_IG_RETRY_SLEEP", "10"))
CYCLE_SLEEP = int(os.getenv("RUN_IG_INTERVAL_SECONDS", "600"))
RUN_LOOP = os.getenv("RUN_IG_LOOP", "0") == "1"


def run_script(script_path):
    script_path = os.path.normpath(script_path)
    for attempt in range(1, RETRY_COUNT + 1):
        logger.info("Iniciando %s (intento %s/%s)...", script_path, attempt, RETRY_COUNT)
        try:
            subprocess.run([sys.executable, script_path], check=True)
            logger.info("Finalizado OK: %s", script_path)
            return True
        except subprocess.CalledProcessError as e:
            logger.error("Fallo %s (codigo %s)", script_path, e.returncode)
            if attempt < RETRY_COUNT:
                time.sleep(RETRY_SLEEP)
            else:
                return False


def main():
    logger.info("run_ig iniciado. Loop: %s", RUN_LOOP)
    while True:
        for script in SCRIPTS:
            ok = run_script(script)
            if not ok:
                logger.warning("Continuando con el siguiente script tras errores: %s", script)
            time.sleep(1)

        if not RUN_LOOP:
            logger.info("Ciclo completado. Modo single-run, saliendo.")
            break

        if CYCLE_SLEEP > 0:
            logger.info("Ciclo completado. Esperando %ss...", CYCLE_SLEEP)
            time.sleep(CYCLE_SLEEP)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Interrumpido por el usuario. Saliendo.")
