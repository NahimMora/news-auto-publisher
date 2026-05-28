import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.image_processor import normalize_for_instagram_news_card

DATA_DIR = os.path.join(BASE_DIR, "data")
FOTOS_DIR = os.path.join(DATA_DIR, "FotosHs")

# Rutas a los logos (ajustar segun tu estructura)
CENTER_LOGO_PATH = os.getenv(
    "CENTER_LOGO_PATH",
    os.path.join(DATA_DIR, "logo_HolaSalta.png"),
)

CORNER_LOGO_PATH = os.getenv(
    "CORNER_LOGO_PATH",
    os.path.join(DATA_DIR, "logo_cuadrado.png"),
)
FOOTER_LOGO_PATH = os.getenv(
    "FOOTER_LOGO_PATH",
    os.path.join(DATA_DIR, "www.HolaSalta.com.png"),
)


def find_sample_images(limit=2):
    """Busca algunas imagenes disponibles en FotosHs."""
    if not os.path.isdir(FOTOS_DIR):
        return []
    images = []
    for name in os.listdir(FOTOS_DIR):
        if name.lower().endswith((".jpg", ".jpeg", ".png")):
            images.append(os.path.join(FOTOS_DIR, name))
        if len(images) >= limit:
            break
    return images


def main():
    # Buscar imagen de ejemplo
    samples = find_sample_images(limit=2)
    if not samples:
        print("[ERROR] No se encontro imagen de ejemplo en data/FotosHs")
        return

    print(f"Imagen de prueba 1: {samples[0]}")
    if len(samples) > 1:
        print(f"Imagen de prueba 2: {samples[1]}")

    # Titulo de ejemplo
    titulo_noticia = (
        "Queres que tu peluqueria rinda mas, participa del taller gratuito de costos y gestion empresarial taller gratuito de costos y gestion empresarial taller gratuito de costos y gestion empresarial"
    )

    # ================================================================
    # Generar card estilo news/institucional
    # ================================================================
    print("\nGenerando news card...")
    
    result = normalize_for_instagram_news_card(
        image_path=samples[0],
        output_filename="news_card_test.jpg",
        folder=DATA_DIR,
        target_size=(1080, 1350),
        title_text=titulo_noticia,
        center_logo_path=CENTER_LOGO_PATH,
        corner_logo_path=CORNER_LOGO_PATH,
        slide_icon_path=(
            os.path.join(DATA_DIR, "icono_deslizar.png")
            if len(samples) > 1
            else None
        ),
        footer_logo_path=FOOTER_LOGO_PATH,
        title_font_path=os.path.join(DATA_DIR, "Anton-Regular.ttf"),
        title_color=(255, 255, 255),
        title_shadow_offset=(0, 3),
        title_shadow_color=(0, 0, 0),
        top_color=(45, 45, 45),
        bottom_color=(45, 45, 45),
    )

    long_title = (
        "Ultimo momento: se confirmaron nuevas medidas para este fin de semana "
        "y recomiendan maxima precaucion en toda la provincia"
    )
    if len(samples) > 1:
        result_long = normalize_for_instagram_news_card(
            image_path=samples[1],
            output_filename="news_card_test_long.jpg",
            folder=DATA_DIR,
            target_size=(1080, 1350),
            title_text=long_title,
            center_logo_path=CENTER_LOGO_PATH,
            corner_logo_path=CORNER_LOGO_PATH,
            slide_icon_path=os.path.join(DATA_DIR, "icono_deslizar.png"),
            footer_logo_path=FOOTER_LOGO_PATH,
            title_font_path=os.path.join(DATA_DIR, "Anton-Regular.ttf"),
            title_color=(255, 255, 255),
            title_shadow_offset=(0, 3),
            title_shadow_color=(0, 0, 0),
            top_color=(45, 45, 45),
            bottom_color=(45, 45, 45),
        )
    else:
        result_long = None

    short_title = "URGENTE EN SALTA"
    result_short = normalize_for_instagram_news_card(
        image_path=samples[0],
        output_filename="news_card_test_short.jpg",
        folder=DATA_DIR,
        target_size=(1080, 1350),
        title_text=short_title,
        center_logo_path=CENTER_LOGO_PATH,
        corner_logo_path=CORNER_LOGO_PATH,
        slide_icon_path=(
            os.path.join(DATA_DIR, "icono_deslizar.png")
            if len(samples) > 1
            else None
        ),
        footer_logo_path=FOOTER_LOGO_PATH,
        title_font_path=os.path.join(DATA_DIR, "Anton-Regular.ttf"),
        title_color=(255, 255, 255),
        title_shadow_offset=(0, 3),
        title_shadow_color=(0, 0, 0),
        top_color=(45, 45, 45),
        bottom_color=(45, 45, 45),
    )

    if result:
        print(f"[OK] News card generada: {result}")
    else:
        print("[ERROR] Fallo la generacion de la news card")
    if result_long:
        print(f"[OK] News card larga generada: {result_long}")
    else:
        print("[ERROR] Fallo la generacion de la news card larga")
    if result_short:
        print(f"[OK] News card corta generada: {result_short}")
    else:
        print("[ERROR] Fallo la generacion de la news card corta")

    print("\n" + "=" * 60)
    print("PRUEBA COMPLETADA")
    print("=" * 60)


if __name__ == "__main__":
    main()
