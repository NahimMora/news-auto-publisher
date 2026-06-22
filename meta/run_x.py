import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import InvalidSessionIdException, WebDriverException
import os
import time
import random
from pathlib import Path
from decouple import config

BASE_DIR = Path(__file__).parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from x_client import XClient
from utils.selenium_chrome import (
    create_chrome_driver_with_retries,
    read_int_env,
    resolve_profile_dir,
)
from utils.social_queue import (
    bootstrap_social_queue,
    compact_social_queue,
    filter_pending_for_x,
    get_active_facebook_page_ids,
    load_social_queue,
    make_x_state_key,
)
from utils.file_manager import load_json, save_json
from utils.pipeline_resume import mark_stage_done

DATA_PATH = BASE_DIR / "data"
STATE_PATH = DATA_PATH / "x_posted.json"
SOCIAL_QUEUE_PATH = DATA_PATH / "noticias_sociales_pendientes.json"
LEGACY_HISTORY_PATH = DATA_PATH / "noticias_facebook.json"
FB_STATE_PATH = DATA_PATH / "fb_posted.json"
WPP_STATE_PATH = DATA_PATH / "wpp_posted.json"
PIPELINE_RESUME_PATH = DATA_PATH / "pipeline_resume_state.json"

CONFIG = {
    "perfil_chrome": resolve_profile_dir(
        ("SOCIAL_X_PROFILE_DIR", "X_CHROME_PROFILE_DIR"),
        "social_media_session_x",
    ),
    "esperar_preview": False,
    "pausa_entre_noticias": (8, 15),
    "grupo_wpp": "HolaSalta Noticias URGENTE",
    "fb_page_ids": (
        config("FB_PAGE_ID_P", default=""),
        config("FB_PAGE_ID_S", default=""),
    ),
    "fb_disabled_page_ids": tuple(
        page_id.strip() for page_id in config("FB_DISABLED_PAGE_IDS", default="").split(",") if page_id.strip()
    ),
}
CONFIG["fb_active_page_ids"] = tuple(
    get_active_facebook_page_ids(CONFIG["fb_page_ids"], CONFIG["fb_disabled_page_ids"])
)


def _load_state():
    data = load_json(str(STATE_PATH), default={"posted": {}})
    if not isinstance(data, dict):
        return {"posted": {}}
    posted = data.get("posted")
    data["posted"] = posted if isinstance(posted, dict) else {}
    return data


def _save_state(state):
    save_json(str(STATE_PATH), state)


def crear_driver():
    try:
        perfil_dir = CONFIG["perfil_chrome"]
        print("Perfil Chrome X:", perfil_dir)

        opciones = Options()
        opciones.add_argument(f"--user-data-dir={perfil_dir}")
        opciones.add_argument("--profile-directory=Default")
        opciones.add_argument("--disable-blink-features=AutomationControlled")
        opciones.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
        opciones.add_experimental_option("useAutomationExtension", False)

        prefs = {
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
            "profile.default_content_setting_values.notifications": 2,
            "session.restore_on_startup": 4,
            "session.startup_urls": ["about:blank"],
            "homepage": "about:blank",
            "homepage_is_newtabpage": False,
            "background_mode.enabled": False,
        }
        opciones.add_experimental_option("prefs", prefs)

        opciones.add_argument("--disable-gpu")
        opciones.add_argument("--no-sandbox")
        opciones.add_argument("--disable-dev-shm-usage")
        opciones.add_argument("--disable-notifications")
        opciones.add_argument("--disable-background-networking")
        opciones.add_argument("--no-default-browser-check")
        opciones.add_argument("--no-first-run")
        opciones.add_argument("--start-maximized")
        opciones.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

        driver = create_chrome_driver_with_retries(
            opciones,
            perfil_dir,
            attempts=read_int_env("SOCIAL_CHROME_START_ATTEMPTS", 3),
            retry_delay=read_int_env("SOCIAL_CHROME_RETRY_DELAY", 5),
            install_message="Iniciando ChromeDriver",
            start_message="Iniciando Chrome...",
        )

        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', { get: () => undefined })"},
        )

        print("Navegador iniciado")
        print("Si X pide login, hazlo manualmente")
        return driver

    except Exception as e:
        print("Error al crear driver:", e)
        raise


def cargar_noticias():
    bootstrap_social_queue(str(SOCIAL_QUEUE_PATH), str(LEGACY_HISTORY_PATH))

    compact_social_queue(
        str(SOCIAL_QUEUE_PATH),
        str(FB_STATE_PATH),
        CONFIG["fb_active_page_ids"],
        str(WPP_STATE_PATH),
        CONFIG["grupo_wpp"],
        str(STATE_PATH),
    )

    state = _load_state()
    pendientes = filter_pending_for_x(load_social_queue(str(SOCIAL_QUEUE_PATH)), state)
    if not pendientes:
        print("No hay noticias pendientes para X.")
        return []

    print("Cargando cola pendiente:", SOCIAL_QUEUE_PATH.name)
    return pendientes


def pausa_aleatoria(min_seg, max_seg):
    pausa = random.uniform(min_seg, max_seg)
    print(f"Esperando {pausa:.1f} segundos...")
    time.sleep(pausa)


def _driver_session_alive(driver):
    if driver is None:
        return False
    try:
        _ = driver.current_url
        return True
    except (InvalidSessionIdException, WebDriverException):
        return False


def _recreate_driver(driver):
    if driver is not None:
        try:
            driver.quit()
        except Exception:
            pass
    print("Sesion de navegador cerrada o invalida. Reiniciando Chrome...")
    nuevo_driver = crear_driver()
    time.sleep(2)
    return nuevo_driver


def publicar_x(driver, noticias):
    print("Iniciando X (Twitter)")

    x_iniciado = False
    for intento in range(3):
        if not _driver_session_alive(driver):
            driver = _recreate_driver(driver)

        x = XClient(driver)
        print(f"Intento {intento + 1}/3 conectando a X...")
        if x.iniciar():
            x_iniciado = True
            break
        if not _driver_session_alive(driver):
            print("El navegador se cerro durante el inicio de X.")
        if intento < 2:
            print("Reintentando en 5 segundos...")
            time.sleep(5)

    if not x_iniciado:
        print("No se pudo iniciar X despues de 3 intentos")
        return driver, False

    print("Total de noticias pendientes:", len(noticias))
    state = _load_state()
    publicados = state["posted"]
    vistos_en_corrida = set()
    exitos = 0
    errores = 0

    for i, noticia in enumerate(noticias, 1):
        print(f"Publicando noticia {i}/{len(noticias)}")

        post_key = make_x_state_key(noticia)
        if post_key in vistos_en_corrida:
            print("Noticia duplicada en la cola, se omite.")
            continue
        vistos_en_corrida.add(post_key)
        if post_key in publicados:
            print("Noticia ya publicada, se omite.")
            continue

        contenido = noticia.get("content", noticia.get("mensaje", str(noticia)))

        x_exitoso = False
        for intento_pub in range(2):
            if x.publicar_mensaje(contenido, CONFIG["esperar_preview"]):
                print(f"Noticia {i} publicada")
                x_exitoso = True
                break
            if intento_pub < 1:
                print("Reintentando publicacion...")
                time.sleep(3)

        if not x_exitoso:
            print(f"Error publicando noticia {i}")
            errores += 1
        else:
            publicados[post_key] = int(time.time())
            _save_state(state)
            mark_stage_done(
                str(PIPELINE_RESUME_PATH),
                noticia,
                "x_done",
                {"network": "x"},
            )
            exitos += 1

        time.sleep(3)

        if i < len(noticias):
            pausa_aleatoria(*CONFIG["pausa_entre_noticias"])

    compact_social_queue(
        str(SOCIAL_QUEUE_PATH),
        str(FB_STATE_PATH),
        CONFIG["fb_active_page_ids"],
        str(WPP_STATE_PATH),
        CONFIG["grupo_wpp"],
        str(STATE_PATH),
    )

    print("Proceso completado.")
    print("Total publicado:", exitos)
    return driver, errores == 0


if __name__ == "__main__":
    print("PUBLICADOR DE X (TWITTER)")

    driver = None
    exit_code = 0

    try:
        noticias = cargar_noticias()
        if not noticias:
            sys.exit(0)

        print(f"{len(noticias)} noticias pendientes cargadas")

        driver = crear_driver()
        time.sleep(2)

        driver, ok = publicar_x(driver, noticias)
        if not ok:
            exit_code = 1

    except Exception as e:
        print("Error inesperado:", e)
        import traceback

        traceback.print_exc()
        exit_code = 1
    finally:
        if driver:
            print("Cerrando navegador en 3 segundos...")
            time.sleep(3)
            try:
                driver.quit()
            except Exception:
                pass
        sys.exit(exit_code)
