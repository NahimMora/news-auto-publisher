import json
import os
import tempfile
from datetime import datetime


def clean_folder(path):
    # Archivos o carpetas que no queremos borrar
    exclude = {"FotosHs"}

    for file in os.listdir(path):
        full_path = os.path.join(path, file)
        protected_historic = file.startswith("noticias_ejecutadas")
        protected_filtered = file == "noticias_filtradas_body_keywords.json"
        if os.path.isfile(full_path) and file not in exclude and not protected_historic and not protected_filtered:
            os.remove(full_path)
    print(f" Carpeta limpiada: {path}")


def _default_json_value(default):
    return default if default is not None else []


def _quarantine_broken_json(path):
    if not os.path.exists(path):
        return None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    broken_path = f"{path}.corrupt_{timestamp}"
    os.replace(path, broken_path)
    return broken_path


def load_json(path, default=None):
    fallback = _default_json_value(default)
    if not os.path.exists(path):
        return fallback

    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        print(f"[WARN] No se pudo leer {path}: {exc}. Se usara el valor por defecto.")
        return fallback

    sanitized = raw.lstrip("\ufeff").replace("\x00", "")
    if not sanitized.strip():
        try:
            broken_path = _quarantine_broken_json(path)
            print(
                f"[WARN] {path} estaba vacio o corrupto. "
                f"Se movio a {broken_path} y se usara el valor por defecto."
            )
        except OSError as exc:
            print(
                f"[WARN] {path} estaba vacio o corrupto y no se pudo mover: {exc}. "
                "Se usara el valor por defecto."
            )
        return fallback

    try:
        data = json.loads(sanitized)
    except json.JSONDecodeError as exc:
        try:
            broken_path = _quarantine_broken_json(path)
            print(
                f"[WARN] JSON invalido en {path}: {exc}. "
                f"Se movio a {broken_path} y se usara el valor por defecto."
            )
        except OSError as move_exc:
            print(
                f"[WARN] JSON invalido en {path}: {exc}. "
                f"No se pudo mover el archivo corrupto: {move_exc}. "
                "Se usara el valor por defecto."
            )
        return fallback

    if sanitized != raw:
        try:
            save_json(path, data)
            print(f"[WARN] Se normalizo el contenido de {path}.")
        except OSError as exc:
            print(f"[WARN] No se pudo normalizar {path}: {exc}")

    return data


def save_json(path, data):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(
        dir=directory,
        prefix=".tmp_json_",
        suffix=".json",
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise
