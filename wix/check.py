import json
import os
import hashlib
from json_wix import preparar_estructura_wix

# ================= CONFIGURACIÓN =================

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(BASE_DIR, "data")

print(f"Directorio de trabajo: {os.getcwd()}")
print(f"Ruta DATA_PATH: {DATA_PATH}")
print(f"¿Existe DATA_PATH?: {os.path.exists(DATA_PATH)}")

if not os.path.exists(DATA_PATH):
    print("No existe el directorio data/")
    exit()

# ================= UTILIDADES =================

def eliminar_ultimo_archivo(prefijo):
    archivos = [
        f for f in os.listdir(DATA_PATH)
        if f.startswith(prefijo) and f.endswith(".json")
    ]
    if not archivos:
        return

    rutas = [os.path.join(DATA_PATH, f) for f in archivos]
    archivo_reciente = max(rutas, key=os.path.getmtime)

    try:
        os.remove(archivo_reciente)
        print(f"Archivo eliminado: {archivo_reciente}")
    except Exception as e:
        print(f"No se pudo eliminar {archivo_reciente}: {e}")

def cargar_o_crear_json(path):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return []
    return []

def _normalizar_texto(texto):
    return " ".join(str(texto).strip().lower().split())

def _make_key(publicacion):
    link = publicacion.get("link") or publicacion.get("url")
    if link:
        base = _normalizar_texto(link)
        return "link:" + hashlib.sha1(base.encode("utf-8")).hexdigest()
    content = publicacion.get("content") or publicacion.get("post") or publicacion.get("mensaje") or ""
    base = _normalizar_texto(content)
    return "content:" + hashlib.sha1(base.encode("utf-8")).hexdigest()

def deduplicar_publicaciones(publicaciones):
    vistas = set()
    resultado = []
    for pub in publicaciones:
        key = _make_key(pub)
        if key in vistas:
            continue
        vistas.add(key)
        resultado.append(pub)
    return resultado

# ================= BUSCAR ARCHIVOS =================

todos_archivos = os.listdir(DATA_PATH)

archivos_noticias = [
    f for f in todos_archivos
    if f.startswith("nuevas_noticias_") and f.endswith(".json")
]

if not archivos_noticias:
    print("No se encontraron archivos de noticias.")
    exit()

print(f"Se encontraron {len(archivos_noticias)} archivos\n")

# ================= PROCESAR NOTICIAS =================

publicaciones = []

for archivo in archivos_noticias:
    print(f"Procesando: {archivo}")
    ruta = os.path.join(DATA_PATH, archivo)

    # Reutilizamos tu función solo para estructurar
    draft_posts = preparar_estructura_wix(ruta, auth_token=None)

    for post in draft_posts:
        titulo = post.get("draftPost", {}).get("title", "Sin título")
        contenido = post.get("draftPost", {}).get("richContent", {})

        entrada = {
            "content": f"{titulo}",
            "body": contenido
        }

        publicaciones.append(entrada)

publicaciones = deduplicar_publicaciones(publicaciones)
print(f"\nTotal de entradas generadas: {len(publicaciones)}")

# ================= GUARDAR FACEBOOK JSON =================

eliminar_ultimo_archivo("noticias_facebook")

ruta_facebook = os.path.join(DATA_PATH, "noticias_facebook.json")

noticias_previas = cargar_o_crear_json(ruta_facebook)
noticias_previas = deduplicar_publicaciones(noticias_previas + publicaciones)

with open(ruta_facebook, "w", encoding="utf-8") as f:
    json.dump(noticias_previas, f, ensure_ascii=False, indent=4)

print("\nArchivo Facebook generado correctamente")
print(f"Ruta: {ruta_facebook}")
print(f"Total acumulado: {len(noticias_previas)}")
