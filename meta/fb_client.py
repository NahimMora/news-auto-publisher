import os
import sys
import time

import facebook as fb
from decouple import config

from facebook_token_manager import get_page_token

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.social_queue import (
    bootstrap_social_queue,
    compact_social_queue,
    filter_pending_for_facebook,
    filter_pending_for_facebook_page,
    get_active_facebook_page_ids,
    load_social_queue,
    make_facebook_state_key,
)
from utils.file_manager import load_json, save_json
from utils.pipeline_resume import mark_stage_done

PAGE_ID_P = config("FB_PAGE_ID_P")
PAGE_ID_S = config("FB_PAGE_ID_S")
DISABLED_PAGE_IDS = [page_id.strip() for page_id in config("FB_DISABLED_PAGE_IDS", default="").split(",") if page_id.strip()]
ACTIVE_PAGE_IDS = get_active_facebook_page_ids([PAGE_ID_P, PAGE_ID_S], DISABLED_PAGE_IDS)

DATA_PATH = os.path.join(BASE_DIR, "data")
STATE_PATH = os.path.join(DATA_PATH, "fb_posted.json")
SOCIAL_QUEUE_PATH = os.path.join(DATA_PATH, "noticias_sociales_pendientes.json")
LEGACY_HISTORY_PATH = os.path.join(DATA_PATH, "noticias_facebook.json")
WPP_STATE_PATH = os.path.join(DATA_PATH, "wpp_posted.json")
X_STATE_PATH = os.path.join(DATA_PATH, "x_posted.json")
PIPELINE_RESUME_PATH = os.path.join(DATA_PATH, "pipeline_resume_state.json")
TEMP_BLOCK_BACKOFF_SECONDS = int(os.getenv("FB_TEMP_BLOCK_BACKOFF_SECONDS", "1800"))
WPP_GROUP_NAME = "HolaSalta Noticias URGENTE"
_access_tokens = {}


def _load_state():
    data = load_json(STATE_PATH, default={"posted": {}, "page_backoff": {}})
    if not isinstance(data, dict):
        return {"posted": {}, "page_backoff": {}}
    posted = data.get("posted")
    page_backoff = data.get("page_backoff")
    data["posted"] = posted if isinstance(posted, dict) else {}
    data["page_backoff"] = page_backoff if isinstance(page_backoff, dict) else {}
    return data


def _save_state(state):
    save_json(STATE_PATH, state)


def _is_temporary_block_error(error):
    message = str(error).lower()
    markers = [
        "bloqueado temporalmente",
        "temporarily blocked",
        "blocked temporarily",
        "permission to perform this action",
    ]
    return any(marker in message for marker in markers)


def _get_page_access_token(page_id):
    if page_id not in _access_tokens:
        _access_tokens[page_id] = get_page_token(page_id)
    return _access_tokens[page_id]


def publicar_en_pagina(page_id, publicaciones, state):
    backoff_until = int(state.get("page_backoff", {}).get(page_id, 0) or 0)
    now = int(time.time())
    if backoff_until > now:
        remaining = backoff_until - now
        print(f"Pagina {page_id} en backoff temporal, se omite por {remaining}s")
        return

    api = fb.GraphAPI(_get_page_access_token(page_id))
    for pub in publicaciones:
        content = pub.get("content") or pub.get("post") or ""
        link = pub.get("link", "")
        state_key = make_facebook_state_key(pub, page_id)
        if state_key in state["posted"]:
            print(f"Publicacion ya realizada, se omite: {link}")
            continue

        try:
            api.put_object(
                parent_object="me",
                connection_name="feed",
                message=content,
                link=link,
            )
        except Exception as e:
            print(f"Error publicando {link}: {e}")
            if _is_temporary_block_error(e):
                state.setdefault("page_backoff", {})[page_id] = int(time.time()) + TEMP_BLOCK_BACKOFF_SECONDS
                _save_state(state)
                print(
                    f"Pagina {page_id} bloqueada temporalmente. "
                    f"Se detiene esta corrida y se reintentara tras {TEMP_BLOCK_BACKOFF_SECONDS}s."
                )
                break
        else:
            print(f"Publicado correctamente: {link}")
            state["posted"][state_key] = int(time.time())
            try:
                _save_state(state)
            except Exception as e:
                print(
                    f"Publicado en Facebook, pero fallo el guardado de estado "
                    f"fb_posted para {link}: {e}"
                )
            try:
                mark_stage_done(
                    PIPELINE_RESUME_PATH,
                    pub,
                    f"facebook_done:{page_id}",
                    {"page_id": str(page_id), "link": link},
                )
            except Exception as e:
                print(
                    f"Publicado en Facebook, pero fallo el checkpoint "
                    f"pipeline_resume para {link}: {e}"
                )

        print("Esperando 30 segundos antes de la siguiente publicacion...")
        time.sleep(30)


if __name__ == "__main__":
    bootstrap_social_queue(SOCIAL_QUEUE_PATH, LEGACY_HISTORY_PATH)

    compact_social_queue(
        SOCIAL_QUEUE_PATH,
        STATE_PATH,
        ACTIVE_PAGE_IDS,
        WPP_STATE_PATH,
        WPP_GROUP_NAME,
        X_STATE_PATH,
    )

    state = _load_state()
    queue = load_social_queue(SOCIAL_QUEUE_PATH)
    publicaciones = filter_pending_for_facebook(queue, state, ACTIVE_PAGE_IDS)

    if DISABLED_PAGE_IDS:
        print(f"Paginas de Facebook deshabilitadas para publicar: {', '.join(DISABLED_PAGE_IDS)}")

    if not ACTIVE_PAGE_IDS:
        print("No hay paginas activas de Facebook para publicar.")
        sys.exit(0)

    if not publicaciones:
        print("No hay publicaciones pendientes para Facebook.")
        sys.exit(0)

    publicaciones_p = filter_pending_for_facebook_page(publicaciones, state, PAGE_ID_P)
    publicaciones_s = filter_pending_for_facebook_page(publicaciones, state, PAGE_ID_S)
    label_p = "DISABLED" if PAGE_ID_P in DISABLED_PAGE_IDS else str(len(publicaciones_p))
    label_s = "DISABLED" if PAGE_ID_S in DISABLED_PAGE_IDS else str(len(publicaciones_s))

    print(
        "Publicaciones pendientes para Facebook: "
        f"{len(publicaciones)} | Pagina {PAGE_ID_P}: {label_p} | "
        f"Pagina {PAGE_ID_S}: {label_s}"
    )

    if PAGE_ID_P in ACTIVE_PAGE_IDS and publicaciones_p:
        publicar_en_pagina(PAGE_ID_P, publicaciones_p, state)
    elif PAGE_ID_P in DISABLED_PAGE_IDS:
        print(f"Pagina {PAGE_ID_P} deshabilitada. Se omite su publicacion.")
    else:
        print(f"No hay publicaciones pendientes para la pagina {PAGE_ID_P}.")

    if PAGE_ID_S in ACTIVE_PAGE_IDS and publicaciones_s:
        publicar_en_pagina(PAGE_ID_S, publicaciones_s, state)
    elif PAGE_ID_S in DISABLED_PAGE_IDS:
        print(f"Pagina {PAGE_ID_S} deshabilitada. Se omite su publicacion.")
    else:
        print(f"No hay publicaciones pendientes para la pagina {PAGE_ID_S}.")

    compact_social_queue(
        SOCIAL_QUEUE_PATH,
        STATE_PATH,
        ACTIVE_PAGE_IDS,
        WPP_STATE_PATH,
        WPP_GROUP_NAME,
        X_STATE_PATH,
    )
