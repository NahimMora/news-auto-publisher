import os
import json
import tkinter as tk
from PIL import Image, ImageTk
import subprocess
import shutil

from utils.file_manager import clean_folder, load_json, save_json

# --- Rutas base ---
DATA_PATH = os.path.join(os.getcwd(), "data")
FOTOS_PATH = os.path.join(DATA_PATH, "FotosHs")

noticias_visibles = []
indice_actual = 0
imagen_actual = None
imagen_pil_original = None


def _normalizar_texto(texto):
    return " ".join(str(texto).strip().lower().split())


def _make_news_key(noticia):
    link = noticia.get("url") or noticia.get("link")
    if link:
        link = str(link).strip()
        if link:
            return f"url:{link.rstrip('/')}/"

    titulo = _normalizar_texto(noticia.get("titulo", ""))
    if titulo:
        return f"titulo:{titulo}"
    return None


def _remove_news_from_source(source_path, target_key):
    noticias_archivo = load_json(source_path, default=[])
    noticias_filtradas = [
        noticia for noticia in noticias_archivo
        if _make_news_key(noticia) != target_key
    ]

    if noticias_filtradas:
        save_json(source_path, noticias_filtradas)
        return

    if os.path.exists(source_path):
        os.remove(source_path)

# --- Toast ---
def mostrar_toast(mensaje, duracion=1500):
    toast = tk.Toplevel(ventana)
    toast.overrideredirect(True)
    toast.config(bg="#333")
    x = ventana.winfo_x() + ventana.winfo_width()//2 - 75
    y = ventana.winfo_y() + 38
    toast.geometry(f"150x38+{x}+{y}")
    tk.Label(toast, text=mensaje, fg="white", bg="#333", font=("Segoe UI", 8, "bold")).pack(expand=True, fill=tk.BOTH)
    toast.after(duracion, toast.destroy)

# --- Abrir en Paint (se conserva por si la necesitás) ---
def abrir_en_paint(ruta):
    if os.path.exists(ruta):
        try:
            subprocess.Popen(["mspaint", ruta])
        except Exception as e:
            mostrar_toast(f"No se pudo abrir: {e}")
    else:
        mostrar_toast("No se encontró el archivo")

# --- Guardar imagen en Downloads (reemplaza la funcionalidad "Original") ---
def guardar_imagen_descargas():
    noticia = noticias_visibles[indice_actual]

    rutas = []
    if noticia.get('imagen'):
        rutas.append(noticia['imagen'])
    elif noticia.get('imagen_optimizada'):
        rutas.append(noticia['imagen_optimizada'])

    # Agregar imágenes secundarias si existen
    if noticia.get('imagenes_secundarias'):
        rutas.extend(noticia['imagenes_secundarias'])

    if not rutas:
        mostrar_toast("No hay imágenes disponibles")
        return

    # 📁 Carpeta FotoHolaSalta dentro de Descargas
    downloads = os.path.join(os.path.expanduser("~"), "Downloads", "FotoHolaSalta")
    os.makedirs(downloads, exist_ok=True)

    for i, ruta_origen in enumerate(rutas, start=1):
        if not os.path.exists(ruta_origen):
            continue

        nombre_base = os.path.splitext(os.path.basename(ruta_origen))[0]
        nombre_dest = os.path.join(downloads, f"{nombre_base}.jpg")

        contador = 1
        while os.path.exists(nombre_dest):
            nombre_dest = os.path.join(downloads, f"{nombre_base} ({contador}).jpg")
            contador += 1

        try:
            with Image.open(ruta_origen) as img:
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img.save(nombre_dest, format="JPEG", quality=95)
        except Exception as e:
            print(f"[Error] No se pudo guardar {ruta_origen}: {e}")

    mostrar_toast("Imágenes guardadas")

def borrar_fotos_carpeta():
    downloads = os.path.join(os.path.expanduser("~"), "Downloads", "FotoHolaSalta")

    if not os.path.exists(downloads):
        mostrar_toast("La carpeta FotoHolaSalta no existe")
        return

    try:
        # Elimina todos los archivos dentro de la carpeta
        for archivo in os.listdir(downloads):
            ruta = os.path.join(downloads, archivo)
            try:
                if os.path.isfile(ruta):
                    os.remove(ruta)
                elif os.path.isdir(ruta):
                    shutil.rmtree(ruta)
            except Exception as e:
                print(f"[Error] No se pudo eliminar {ruta}: {e}")

        mostrar_toast("🗑️ Fotos borradas de FotoHolaSalta")
    except Exception as e:
        mostrar_toast(f"Error al borrar fotos: {e}")

# --- Ejecutar limpiar fotos ---
def ejecutar_limpiar_fotos():
    try:
        BASE_PATH = os.path.join(os.getcwd(), "data")
        FOTOS_PATH = os.path.join(BASE_PATH, "FotosHs")
        clean_folder(FOTOS_PATH)
        mostrar_toast("Fotos limpiadas ✅")
    except Exception as e:
        mostrar_toast(f"Error: {e}")

# --- Copiar título ---
def copiar_titulo():
    noticia = noticias_visibles[indice_actual]
    ventana.clipboard_clear()
    ventana.clipboard_append(noticia.get('titulo', ''))
    ventana.update()
    mostrar_toast("Título copiado ✅")

# --- Copiar texto (parrafos con un enter entre medio) ---
def copiar_texto():
    noticia = noticias_visibles[indice_actual]
    texto = "\n\n".join(noticia.get('parrafos', []))
    ventana.clipboard_clear()
    ventana.clipboard_append(texto)
    ventana.update()
    mostrar_toast("Texto copiado ✅")

# --- Copiar para Instagram (título + párrafos; cortar antes de 2000 chars en párrafo) ---
def copiar_para_instagram():
    noticia = noticias_visibles[indice_actual]
    titulo = noticia.get('titulo', '').strip()
    parrafos = [p.strip() for p in noticia.get('parrafos', [])]

    # Construir texto incluyendo título y luego párrafos, cada bloque separado por doble salto
    bloques = []
    if titulo:
        bloques.append(titulo)
    bloques.extend(parrafos)

    texto_completo = ""
    limite = 2000

    for i, bloque in enumerate(bloques):
        candidato = bloque if texto_completo == "" else texto_completo + "\n\n" + bloque
        # Si candidato ya supera el límite, no agregar este bloque: cortar antes y añadir aviso
        if len(candidato) > limite:
            if texto_completo == "":
                # El primer bloque ya supera el límite (muy raro); truncar el bloque mismo sin cortar palabra:
                texto_truncado = bloque[:limite].rstrip()
                texto_final = texto_truncado + "\n\nNoticia completa en www.HolaSalta.com"
                ventana.clipboard_clear()
                ventana.clipboard_append(texto_final)
                ventana.update()
                mostrar_toast("Instagram copiado (recortado) ✅")
                return
            else:
                # Añadir aviso al texto_actual y copiar
                texto_final = texto_completo + "\n\nNoticia completa en www.HolaSalta.com"
                ventana.clipboard_clear()
                ventana.clipboard_append(texto_final)
                ventana.update()
                mostrar_toast("Instagram copiado (recortado) ✅")
                return
        else:
            texto_completo = candidato

    # Si llegó acá, todo entró dentro del límite
    ventana.clipboard_clear()
    ventana.clipboard_append(texto_completo)
    ventana.update()
    mostrar_toast("Instagram copiado ✅")

# --- Ocultar noticia ---
def ocultar_noticia():
    global indice_actual, noticias_visibles
    if not noticias_visibles:
        return
    noticia_borrada = noticias_visibles.pop(indice_actual)
    target_key = _make_news_key(noticia_borrada)
    source_paths = {
        noticia.get("__source_file")
        for noticia in [noticia_borrada, *noticias_visibles]
        if _make_news_key(noticia) == target_key and noticia.get("__source_file")
    }
    for source_path in source_paths:
        _remove_news_from_source(source_path, target_key)
    noticias_visibles = [
        noticia for noticia in noticias_visibles
        if _make_news_key(noticia) != target_key
    ]
    mostrar_toast(f"Ocultada: {noticia_borrada.get('titulo', '')[:40]}...")
    if indice_actual >= len(noticias_visibles):
        indice_actual = max(0, len(noticias_visibles) - 1)
    if noticias_visibles:
        actualizar_contador()
        mostrar_noticia()
    else:
        for widget in frame_tarjeta.winfo_children():
            widget.destroy()
        actualizar_contador()

# --- Redimensionar imagen ---
def redimensionar_imagen(event=None):
    global imagen_actual, imagen_pil_original
    if imagen_pil_original is None:
        return
    ancho_disp = int(ventana.winfo_width() * 0.26)   # antes 0.35 → 0.35*0.75
    alto_disp = int(ventana.winfo_height() * 0.19)   # antes 0.25 → 0.25*0.75
    img_ancho, img_alto = imagen_pil_original.size
    ratio = min(ancho_disp / img_ancho, alto_disp / img_alto)
    nuevo_ancho = int(img_ancho * ratio)
    nuevo_alto = int(img_alto * ratio)
    img_redimensionada = imagen_pil_original.resize((nuevo_ancho, nuevo_alto), Image.Resampling.LANCZOS)
    imagen_actual = ImageTk.PhotoImage(img_redimensionada)
    for widget in frame_contenido_con_imagen.winfo_children():
        if isinstance(widget, tk.Label) and hasattr(widget, 'es_imagen'):
            widget.config(image=imagen_actual)
            break

# --- Mostrar noticia ---
def mostrar_noticia():
    global indice_actual, imagen_actual, imagen_pil_original, frame_contenido_con_imagen
    if not noticias_visibles:
        lbl_contador.config(text="No hay noticias visibles")
        return

    noticia = noticias_visibles[indice_actual]
    for widget in frame_tarjeta.winfo_children():
        widget.destroy()

    # Título
    titulo_area = tk.Text(frame_tarjeta, wrap=tk.WORD, font=("Segoe UI", 12, "bold"), bg="#FFFFFF", bd=0, height=2)
    titulo_area.insert(tk.END, noticia.get('titulo', 'Sin título'))
    titulo_area.pack(pady=(11, 8), fill=tk.X, padx=11)

    frame_contenido_con_imagen = tk.Frame(frame_tarjeta, bg="#FFFFFF")
    frame_contenido_con_imagen.pack(fill=tk.BOTH, expand=True, padx=11, pady=(0, 8))

    ruta_img = noticia.get('imagen_optimizada') or noticia.get('imagen', '')
    if ruta_img and os.path.exists(ruta_img):
        try:
            imagen_pil_original = Image.open(ruta_img)
            ancho_disp = int(ventana.winfo_width() * 0.26)
            alto_disp = int(ventana.winfo_height() * 0.19)
            img_ancho, img_alto = imagen_pil_original.size
            ratio = min(ancho_disp / img_ancho, alto_disp / img_alto)
            nuevo_ancho = int(img_ancho * ratio)
            nuevo_alto = int(img_alto * ratio)
            img_redimensionada = imagen_pil_original.resize((nuevo_ancho, nuevo_alto), Image.Resampling.LANCZOS)
            imagen_actual = ImageTk.PhotoImage(img_redimensionada)
            lbl_img = tk.Label(frame_contenido_con_imagen, image=imagen_actual, bg="#FFFFFF")
            lbl_img.es_imagen = True
            lbl_img.pack(side=tk.LEFT, padx=(0, 8), anchor='n')
        except:
            tk.Label(frame_contenido_con_imagen, text="[Imagen no disponible]", bg="#FFFFFF", fg="gray").pack(side=tk.LEFT, padx=(0,8))
    else:
        tk.Label(frame_contenido_con_imagen, text="[Imagen no encontrada]", bg="#FFFFFF", fg="gray").pack(side=tk.LEFT, padx=(0,8))

    texto_area = tk.Text(frame_contenido_con_imagen, wrap=tk.WORD, font=("Segoe UI", 8), bg="#FFFFFF", bd=0)
    texto_area.insert(tk.END, "\n\n".join(noticia.get('parrafos', [])))
    texto_area.config(state=tk.DISABLED)
    texto_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    # Botones
    frame_acciones = tk.Frame(frame_tarjeta, bg="#FFFFFF")
    frame_acciones.pack(pady=8, fill=tk.X)

    frame_botones_centro = tk.Frame(frame_acciones, bg="#FFFFFF")
    frame_botones_centro.pack()

    estilo_btn = {"font": ("Segoe UI", 7, "bold"), "padx":6, "pady":3, "relief":"flat"}
    # Copiar título y texto (se mantienen)
    tk.Button(frame_botones_centro, text="📋 Copiar título", command=copiar_titulo, bg="#E1E1E1", fg="#333", **estilo_btn).pack(side=tk.LEFT, padx=3)
    tk.Button(frame_botones_centro, text="📄 Copiar texto", command=copiar_texto, bg="#E1E1E1", fg="#333", **estilo_btn).pack(side=tk.LEFT, padx=3)
    # Nuevo botón Instagram
    tk.Button(frame_botones_centro, text="📷 Instagram", command=copiar_para_instagram, bg="#E1E1E1", fg="#333", **estilo_btn).pack(side=tk.LEFT, padx=3)

    frame_img = tk.Frame(frame_tarjeta, bg="#FFFFFF")
    frame_img.pack(pady=(4, 8), fill=tk.X)

    frame_img_centro = tk.Frame(frame_img, bg="#FFFFFF")
    frame_img_centro.pack()

    # Reemplazamos "Original" por "Guardar imagen" y quitamos "Optimizada"
    tk.Button(frame_img_centro, text="💾 Guardar imagen", command=guardar_imagen_descargas, bg="#0078D7", fg="white", **estilo_btn).pack(side=tk.LEFT, padx=3)
    tk.Button(frame_img_centro, text="🗑️ Ocultar", command=ocultar_noticia, bg="#DC3545", fg="white", **estilo_btn).pack(side=tk.LEFT, padx=3)
    tk.Button(frame_img_centro, text="🗑️ Borrar fotos", command=borrar_fotos_carpeta, bg="#35DCC6", fg="white", **estilo_btn).pack(side=tk.LEFT, padx=3)

# --- Navegación ---
def siguiente():
    global indice_actual
    if indice_actual < len(noticias_visibles)-1:
        indice_actual += 1
        actualizar_contador()
        mostrar_noticia()

def anterior():
    global indice_actual
    if indice_actual > 0:
        indice_actual -= 1
        actualizar_contador()
        mostrar_noticia()

# --- Cargar ---
def cargar_noticias(tipo):
    global noticias_visibles, indice_actual
    archivos = [
        os.path.join(DATA_PATH, f)
        for f in os.listdir(DATA_PATH)
        if f.startswith(tipo) and f.endswith('.json')
    ]
    if not archivos:
        mostrar_toast("Sin archivos")
        return

    noticias_visibles = []
    vistos = set()
    for archivo in sorted(archivos, key=os.path.getmtime):
        noticias = load_json(archivo, default=[])
        for noticia in noticias:
            if not isinstance(noticia, dict):
                continue
            key = _make_news_key(noticia)
            if key and key in vistos:
                continue
            noticia_con_origen = noticia.copy()
            noticia_con_origen["__source_file"] = archivo
            noticias_visibles.append(noticia_con_origen)
            if key:
                vistos.add(key)

    indice_actual = 0
    frame_principal.pack_forget()
    frame_superior.pack(fill=tk.X, pady=8)
    frame_tarjeta.pack(padx=15, pady=(0,15), fill=tk.BOTH, expand=True)
    actualizar_contador()
    mostrar_noticia()

def volver_menu():
    global noticias_visibles, indice_actual, imagen_pil_original
    noticias_visibles = []
    indice_actual = 0
    imagen_pil_original = None
    frame_superior.pack_forget()
    frame_tarjeta.pack_forget()
    frame_principal.pack(expand=True, fill=tk.BOTH)

def actualizar_contador():
    if noticias_visibles:
        lbl_contador.config(text=f"{indice_actual+1}/{len(noticias_visibles)}")
    else:
        lbl_contador.config(text="Vacío")

# --- Centrar ventana ---
def centrar_ventana(ventana, ancho, alto):
    ancho_pantalla = ventana.winfo_screenwidth()
    alto_pantalla = ventana.winfo_screenheight()
    x = (ancho_pantalla - ancho) // 2
    y = (alto_pantalla - alto) // 2
    ventana.geometry(f"{ancho}x{alto}+{x}+{y}")

# --- Ventana principal ---
ventana = tk.Tk()
ventana.title("📰 Noticias Salta (75%)")
ventana.config(bg="#F4F4F4")

# Tamaño reducido al 75 %
ancho_inicial = int(900 * 0.75)
alto_inicial = int(800 * 0.75)
centrar_ventana(ventana, ancho_inicial, alto_inicial)
ventana.minsize(375, 300)

# Frame superior
frame_superior = tk.Frame(ventana, bg="#F4F4F4")

btn_volver = tk.Button(frame_superior, text="⬅️ Volver", command=volver_menu,
                       font=("Segoe UI", 8, "bold"), bg="#6C757D", fg="white",
                       padx=8, pady=3, relief="flat")
btn_volver.pack(side=tk.LEFT, padx=15)

frame_nav_centro = tk.Frame(frame_superior, bg="#F4F4F4")
frame_nav_centro.pack(side=tk.LEFT, expand=True)

estilo_nav = {"font": ("Segoe UI", 8, "bold"), "padx":8, "pady":3, "relief":"flat"}
tk.Button(frame_nav_centro, text="← Anterior", command=anterior, bg="#DADADA", fg="#333", **estilo_nav).pack(side=tk.LEFT, padx=4)
tk.Button(frame_nav_centro, text="Siguiente →", command=siguiente, bg="#DADADA", fg="#333", **estilo_nav).pack(side=tk.LEFT, padx=4)

lbl_contador = tk.Label(frame_superior, text="", bg="#F4F4F4", fg="#333",
                        font=("Segoe UI", 9, "bold"))
lbl_contador.pack(side=tk.RIGHT, padx=15)

# Menú principal
frame_principal = tk.Frame(ventana, bg="#F4F4F4")
frame_principal.pack(expand=True, fill=tk.BOTH)

tk.Label(frame_principal, text="Selecciona la fuente de noticias", font=("Segoe UI", 12, "bold"), bg="#F4F4F4").pack(pady=20)

tk.Button(frame_principal, text="Salta Gob", font=("Segoe UI", 10), width=15, bg="#0078D7", fg="white",
          command=lambda: cargar_noticias("nuevas_noticias_sg")).pack(pady=7)
tk.Button(frame_principal, text="Municipalidad Salta", font=("Segoe UI", 10), width=15, bg="#28A745", fg="white",
          command=lambda: cargar_noticias("nuevas_noticias_ms")).pack(pady=7)
tk.Button(frame_principal, text="Prensa Policia", font=("Segoe UI", 10), width=15, bg="#C1B812", fg="white",
          command=lambda: cargar_noticias("nuevas_noticias_pp")).pack(pady=7)
tk.Button(frame_principal, text="🧹 Limpiar fotos", font=("Segoe UI", 10), width=15, bg="#DC3545", fg="white",
          command=ejecutar_limpiar_fotos).pack(pady=7)

# Tarjeta
frame_tarjeta = tk.Frame(ventana, bg="#FFFFFF", relief="groove", bd=2)

ventana.bind("<Configure>", redimensionar_imagen)
ventana.mainloop()
