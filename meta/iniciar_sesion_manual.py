import os
import sys
import time
from pathlib import Path

from selenium.webdriver.chrome.options import Options

BASE_DIR = Path(__file__).parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.selenium_chrome import (
    create_chrome_driver_with_retries,
    read_int_env,
    resolve_profile_dir,
)


WPP_PROFILE_DIR = resolve_profile_dir(
    ("SOCIAL_WPP_PROFILE_DIR", "WPP_CHROME_PROFILE_DIR"),
    "social_media_session_wpp",
)
X_PROFILE_DIR = resolve_profile_dir(
    ("SOCIAL_X_PROFILE_DIR", "X_CHROME_PROFILE_DIR"),
    "social_media_session_x",
)


def build_options(profile_dir):
    opciones = Options()
    opciones.add_argument(f"--user-data-dir={profile_dir}")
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
    opciones.add_argument("--disable-background-networking")
    opciones.add_argument("--no-default-browser-check")
    opciones.add_argument("--no-first-run")
    opciones.add_argument("--start-maximized")
    opciones.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    return opciones


def crear_driver(profile_dir):
    driver = create_chrome_driver_with_retries(
        build_options(profile_dir),
        profile_dir,
        attempts=read_int_env("SOCIAL_CHROME_START_ATTEMPTS", 3),
        retry_delay=read_int_env("SOCIAL_CHROME_RETRY_DELAY", 5),
        install_message="Descargando/verificando ChromeDriver...",
        start_message="Iniciando Chrome...",
    )

    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": """
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                });
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [1, 2, 3, 4, 5]
                });
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['en-US', 'en']
                });
                window.chrome = {
                    runtime: {}
                };
            """
        },
    )
    return driver


def abrir_y_esperar(profile_dir, url, nombre):
    print("\n" + "=" * 70)
    print(nombre)
    print("=" * 70)
    print(f"Perfil: {profile_dir}")

    driver = crear_driver(profile_dir)
    try:
        driver.get(url)
        print(f"\n{nombre} abierto.")
        print("Inicia sesion manualmente si hace falta y espera a que cargue completo.")
        input("Cuando termines, presiona ENTER para cerrar este navegador...")
        time.sleep(2)
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def main():
    print("=" * 70)
    print("SCRIPT PARA INICIAR SESION MANUALMENTE")
    print("=" * 70)
    print("\nEste script abre perfiles separados para WhatsApp y X.")
    print("Las sesiones se guardan para uso futuro.\n")

    input("Presiona ENTER para abrir WhatsApp Web...")
    abrir_y_esperar(WPP_PROFILE_DIR, "https://web.whatsapp.com/", "WHATSAPP")

    input("\nPresiona ENTER para abrir X (Twitter)...")
    abrir_y_esperar(X_PROFILE_DIR, "https://x.com/home", "X (TWITTER)")

    print("\n" + "=" * 70)
    print("SESIONES GUARDADAS")
    print("=" * 70)
    print(f"WhatsApp: {WPP_PROFILE_DIR}")
    print(f"X: {X_PROFILE_DIR}")
    print("\nAhora puedes ejecutar los publicadores.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
