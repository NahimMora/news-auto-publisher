import os
from PIL import Image

def crop_height_proportionally(ruta_imagen):
    try:
        img = Image.open(ruta_imagen)
        ancho_actual, alto_actual = img.size

        # Ratio horizontal requerido por Instagram
        RATIO = 1.91  # ancho / alto

        # Calcular altura ideal según el ancho actual
        nueva_altura = int(ancho_actual / RATIO)

        # Si la altura ideal es menor al alto actual → recortamos al centro
        if nueva_altura < alto_actual:
            top = (alto_actual - nueva_altura) // 2
            bottom = top + nueva_altura
            img_cortada = img.crop((0, top, ancho_actual, bottom))
        else:
            # Si la imagen es muy baja (ancha), recortamos ancho
            nueva_anchura = int(alto_actual * RATIO)
            if nueva_anchura < ancho_actual:
                left = (ancho_actual - nueva_anchura) // 2
                right = left + nueva_anchura
                img_cortada = img.crop((left, 0, right, alto_actual))
            else:
                img_cortada = img
                print("No se recortó: relación no ajustable sin deformar.")

        # Guardar
        img_cortada.save(ruta_imagen, format="JPEG", quality=95)

        return ruta_imagen

    except Exception as e:
        print(f"[ERROR] al recortar {ruta_imagen}: {e}")
        return None
