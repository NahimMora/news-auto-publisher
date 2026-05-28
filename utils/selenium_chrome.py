import os
import time
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import SessionNotCreatedException
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager


PROFILE_IN_USE_TEXT = "user data directory is already in use"


def resolve_profile_dir(env_names, default_folder):
    for env_name in env_names:
        value = os.getenv(env_name, "").strip()
        if value:
            return os.path.abspath(os.path.expandvars(os.path.expanduser(value)))
    return os.path.join(os.path.expanduser("~"), default_folder)


def ensure_profile_dir(profile_dir):
    Path(profile_dir).mkdir(parents=True, exist_ok=True)


def read_int_env(env_name, default, min_value=1):
    try:
        return max(min_value, int(os.getenv(env_name, str(default))))
    except (TypeError, ValueError):
        return default


def is_profile_in_use_error(exc):
    return PROFILE_IN_USE_TEXT in str(exc).lower()


def create_chrome_driver_with_retries(
    options,
    profile_dir,
    attempts=3,
    retry_delay=5,
    log=print,
    install_message="Descargando/verificando ChromeDriver...",
    start_message="Iniciando Chrome...",
):
    ensure_profile_dir(profile_dir)

    log(install_message)
    driver_path = ChromeDriverManager().install()
    last_exc = None

    for attempt in range(1, attempts + 1):
        suffix = f" (intento {attempt}/{attempts})" if attempts > 1 else ""
        log(f"{start_message}{suffix}")
        service = Service(driver_path)
        try:
            return webdriver.Chrome(service=service, options=options)
        except SessionNotCreatedException as exc:
            try:
                service.stop()
            except Exception:
                pass
            if not is_profile_in_use_error(exc):
                raise
            last_exc = exc
            log(f"Perfil de Chrome en uso: {profile_dir}")
            if attempt < attempts:
                log(f"Reintentando en {retry_delay}s...")
                time.sleep(retry_delay)
                continue
            log("No se pudo iniciar Chrome: el perfil sigue en uso.")

    if last_exc:
        raise last_exc
    raise RuntimeError("No se pudo iniciar Chrome.")
