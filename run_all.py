import os
import subprocess
import sys
import time

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv()

DATA_PATH = os.path.join(os.getcwd(), "data")

UI_PATH = os.path.join(os.getcwd(), "ui")
SALTAGOB_SCRAPER_ENABLED = (
    os.getenv("SALTAGOB_SCRAPER_ENABLED", "0").strip().lower()
    in {"1", "true", "yes", "on"}
)

def eliminar_ultimo_archivo(prefijo):
    archivos = [f for f in os.listdir(DATA_PATH) if f.startswith(prefijo) and f.endswith(".json")]
    if not archivos:
        print(f"No se encontró ningún archivo con prefijo {prefijo}")
        return
    archivos_rutas = [os.path.join(DATA_PATH, f) for f in archivos]
    archivo_reciente = max(archivos_rutas, key=os.path.getmtime)
    try:
        os.remove(archivo_reciente)
        print(f"Eliminado: {archivo_reciente}")
    except Exception as e:
        print(f"No se pudo eliminar {archivo_reciente}: {e}")

scripts = [
    os.path.join(os.getcwd(), "main_PP.py"),
]

if SALTAGOB_SCRAPER_ENABLED:
    scripts.append(os.path.join(os.getcwd(), "main_SG.py"))
else:
    print(
        "[INFO][SG] Scraper de Salta Gobierno desactivado. "
        "Para reactivarlo, definir SALTAGOB_SCRAPER_ENABLED=1."
    )

scripts.extend(
    [
        os.path.join(os.getcwd(), "main_MS.py"),
        os.path.join(os.getcwd(), "openIA", "rewrite_news.py"),
    ]
)


for i, script in enumerate(scripts):
    print(f"Iniciando {script}...")
    try:
        subprocess.run([sys.executable, "-u", script], check=True)
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] Fallo {script} (codigo {e.returncode}). Se continua con el siguiente.")
    except Exception as e:
        print(f"[ERROR] Error inesperado en {script}: {e}. Se continua con el siguiente.")
    time.sleep(1)
