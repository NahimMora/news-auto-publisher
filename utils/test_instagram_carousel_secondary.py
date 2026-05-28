import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.image_processor import normalize_for_instagram_carousel_secondary

DATA_DIR = os.path.join(BASE_DIR, "data")
FOTOS_DIR = os.path.join(DATA_DIR, "FotosHs")

BOTTOM_LOGO_PATH = os.getenv(
    "BOTTOM_LOGO_PATH",
    os.path.join(DATA_DIR, "logo_HolaSalta.png"),
)
CORNER_LOGO_PATH = os.getenv(
    "CORNER_LOGO_PATH",
    os.path.join(DATA_DIR, "logo_cuadrado.png"),
)


def find_sample_images(limit=2):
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
    samples = find_sample_images(limit=2)
    if not samples:
        print("[ERROR] No se encontro imagen de ejemplo en data/FotosHs")
        return

    for idx, sample in enumerate(samples, start=1):
        output_name = f"carousel_secondary_test_{idx}.jpg"
        result = normalize_for_instagram_carousel_secondary(
            sample,
            output_filename=output_name,
            folder=DATA_DIR,
            target_size=(1080, 1350),
            corner_logo_path=CORNER_LOGO_PATH,
            bottom_logo_path=BOTTOM_LOGO_PATH,
        )
        if result:
            print(f"[OK] Imagen secundaria generada: {result}")
        else:
            print("[ERROR] Fallo la generacion de la imagen secundaria")


if __name__ == "__main__":
    main()
