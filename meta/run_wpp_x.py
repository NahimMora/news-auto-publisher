from selenium.webdriver.chrome.options import Options
import os
import sys
import time
import random
from datetime import datetime
from pathlib import Path
from decouple import config

BASE_DIR = Path(__file__).parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from wpp_client import WhatsAppClient
from utils.file_manager import load_json, save_json
from utils.pipeline_resume import mark_stage_done
from utils.selenium_chrome import (
    create_chrome_driver_with_retries,
    read_int_env,
    resolve_profile_dir,
)
from utils.social_queue import (
    bootstrap_social_queue,
    compact_social_queue,
    filter_pending_for_wpp,
    get_active_facebook_page_ids,
    load_social_queue,
    make_wpp_state_key,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA_PATH = BASE_DIR / "data"
STATE_PATH = DATA_PATH / "wpp_posted.json"
SOCIAL_QUEUE_PATH = DATA_PATH / "noticias_sociales_pendientes.json"
LEGACY_HISTORY_PATH = DATA_PATH / "noticias_facebook.json"
FB_STATE_PATH = DATA_PATH / "fb_posted.json"
X_STATE_PATH = DATA_PATH / "x_posted.json"
PIPELINE_RESUME_PATH = DATA_PATH / "pipeline_resume_state.json"

CONFIG = {
    "perfil_chrome": resolve_profile_dir(
        ("SOCIAL_WPP_PROFILE_DIR", "WPP_CHROME_PROFILE_DIR"),
        "social_media_session_wpp",
    ),
    "grupo_wpp": "HolaSalta Noticias URGENTE",
    "esperar_preview": True,
    "num_refrescos": 3,
    "delay_refresco": 5,
    "pausa_entre_noticias": (2, 7),
    "hora_inicio": read_int_env("WPP_ALLOWED_START_HOUR", 9, min_value=0),
    "hora_fin": read_int_env("WPP_ALLOWED_END_HOUR", 0, min_value=0),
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


def _normalize_hour(hour):
    hour = int(hour)
    if hour == 24:
        return 0
    return max(0, min(23, hour))


def _hour_label(hour):
    hour = _normalize_hour(hour)
    return "00:00" if hour == 0 else f"{hour:02d}:00"


def _wpp_allowed_now(now=None):
    now = now or datetime.now()
    start = _normalize_hour(CONFIG["hora_inicio"])
    end = _normalize_hour(CONFIG["hora_fin"])
    current_hour = now.hour

    if start == end:
        return True
    if start < end:
        return start <= current_hour < end
    return current_hour >= start or current_hour < end


def _wpp_window_label():
    return f"{_hour_label(CONFIG['hora_inicio'])} a {_hour_label(CONFIG['hora_fin'])}"


def crear_driver():
    try:
        perfil_dir = CONFIG["perfil_chrome"]
        print(f" Perfil Chrome WhatsApp: {perfil_dir}")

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
        opciones.add_argument("--lang=es")
        opciones.add_argument(
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )

        driver = create_chrome_driver_with_retries(
            opciones,
            perfil_dir,
            attempts=read_int_env("SOCIAL_CHROME_START_ATTEMPTS", 3),
            retry_delay=read_int_env("SOCIAL_CHROME_RETRY_DELAY", 5),
            install_message=" Descargando/verificando ChromeDriver...",
            start_message=" Iniciando Chrome...",
        )

        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
                    Object.defineProperty(navigator, 'webdriver', {
                        get: () => undefined
                    });
                """
            },
        )

        print(" Navegador iniciado correctamente\n")
        return driver

    except Exception as e:
        print(f" Error al crear el driver: {e}")
        raise


def cargar_noticias():
    bootstrap_social_queue(str(SOCIAL_QUEUE_PATH), str(LEGACY_HISTORY_PATH))

    compact_social_queue(
        str(SOCIAL_QUEUE_PATH),
        str(FB_STATE_PATH),
        CONFIG["fb_active_page_ids"],
        str(STATE_PATH),
        CONFIG["grupo_wpp"],
        str(X_STATE_PATH),
    )

    state = _load_state()
    pendientes = filter_pending_for_wpp(
        load_social_queue(str(SOCIAL_QUEUE_PATH)),
        state,
        CONFIG["grupo_wpp"],
    )

    if not pendientes:
        print(" No hay noticias pendientes para WhatsApp.")
        return []

    print(f" Cargando cola pendiente: {SOCIAL_QUEUE_PATH.name}")
    return pendientes


def pausa_aleatoria(min_seg, max_seg):
    pausa = random.uniform(min_seg, max_seg)
    print(f" Esperando {pausa:.1f} segundos...")
    time.sleep(pausa)


def publicar_wpp(driver, noticias):
    wpp = WhatsAppClient(driver)

    print("\n" + "=" * 70)
    print(" INICIANDO WHATSAPP WEB")
    print("=" * 70)

    if not wpp.iniciar():
        print(" Error al iniciar WhatsApp")
        return False

    print(f"\n Total de noticias pendientes: {len(noticias)}")
    print(f" Refrescos de preview: {CONFIG['num_refrescos']} veces")
    print(f" Delay entre refrescos: {CONFIG['delay_refresco']}s")
    print("=" * 70)

    errores = 0
    exitos = 0
    state = _load_state()
    publicados = state["posted"]
    vistos_en_corrida = set()

    for i, noticia in enumerate(noticias, 1):
        print(f"\n{'=' * 70}")
        print(f"[{i}/{len(noticias)}] PUBLICANDO NOTICIA #{i}")
        print("=" * 70)

        post_key = make_wpp_state_key(noticia, CONFIG["grupo_wpp"])
        if post_key in vistos_en_corrida:
            print(" Noticia duplicada en la cola, se omite.")
            continue
        vistos_en_corrida.add(post_key)
        if post_key in publicados:
            print(" Noticia ya publicada, se omite.")
            continue

        contenido = noticia.get("content", noticia.get("mensaje", str(noticia)))
        preview = contenido[:100] + "..." if len(contenido) > 100 else contenido
        print(f" Preview: {preview}")

        resultado = wpp.enviar_mensaje(
            grupo=CONFIG["grupo_wpp"],
            mensaje=contenido,
            esperar_preview_flag=CONFIG["esperar_preview"],
            num_refrescos=CONFIG["num_refrescos"],
            delay_refresco=CONFIG["delay_refresco"],
        )

        if resultado:
            print(f" Noticia {i} publicada correctamente")
            exitos += 1
            publicados[post_key] = int(time.time())
            _save_state(state)
            mark_stage_done(
                str(PIPELINE_RESUME_PATH),
                noticia,
                "wpp_done",
                {"group_name": CONFIG["grupo_wpp"]},
            )
        else:
            print(f" Error publicando noticia {i}")
            errores += 1

        wpp.cerrar_busqueda()
        time.sleep(2)

        if i < len(noticias):
            pausa_aleatoria(*CONFIG["pausa_entre_noticias"])

    print("\n" + "=" * 70)
    print(" PROCESO COMPLETADO")
    print(f" Exitosas: {exitos} | Errores: {errores} | Total: {len(noticias)}")
    print("=" * 70)

    compact_social_queue(
        str(SOCIAL_QUEUE_PATH),
        str(FB_STATE_PATH),
        CONFIG["fb_active_page_ids"],
        str(STATE_PATH),
        CONFIG["grupo_wpp"],
        str(X_STATE_PATH),
    )
    return errores == 0


if __name__ == "__main__":
    print("=" * 70)
    print("         PUBLICADOR DE WHATSAPP - HOLASALTA")
    print("=" * 70)

    driver = None
    exit_code = 0

    try:
        noticias = cargar_noticias()
        if not noticias:
            sys.exit(0)

        print(f"\n {len(noticias)} noticias pendientes cargadas")
        print(f" Grupo: {CONFIG['grupo_wpp']}")
        print(f" Horario permitido WhatsApp: {_wpp_window_label()}")

        if not _wpp_allowed_now():
            print(
                " Fuera del horario permitido para WhatsApp. "
                f"Quedan {len(noticias)} noticias en la cola: {SOCIAL_QUEUE_PATH.name}"
            )
            sys.exit(0)

        print(f"  Pausa entre noticias: {CONFIG['pausa_entre_noticias'][0]}-{CONFIG['pausa_entre_noticias'][1]}s")
        print(f" Refrescos: {CONFIG['num_refrescos']} veces")
        print(f"  Delay: {CONFIG['delay_refresco']}s entre refrescos")

        driver = crear_driver()
        time.sleep(2)

        if not publicar_wpp(driver, noticias):
            exit_code = 1

    except FileNotFoundError:
        print("\n ERROR: No se encontro el archivo de noticias")
        exit_code = 1
    except KeyboardInterrupt:
        print("\n\n  Proceso interrumpido por el usuario")
        exit_code = 130
    except Exception as e:
        print(f"\n ERROR INESPERADO: {e}")
        import traceback

        traceback.print_exc()
        exit_code = 1
    finally:
        if driver:
            print("\n Cerrando navegador en 3 segundos...")
            time.sleep(3)
            try:
                driver.quit()
            except Exception:
                pass
        sys.exit(exit_code)
