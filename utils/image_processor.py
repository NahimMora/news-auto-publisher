import os
import re
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def sanitize_filename(name):
    """Limpia nombres de archivo."""
    name = name.replace(' ', '_')
    name = re.sub(r'[^\w\-_.]', '', name)
    return name


def process_image(
    url_or_path,
    filename,
    folder,
    target_width=700,
    max_width=1080,
    session=None,
    timeout=10,
    headers=None,
    verify=False,
    image_bytes=None,
):
    """
    Descarga o abre una imagen, garantiza que tenga al menos 'target_width' de ancho,
    la redimensiona si excede max_width y la guarda como JPEG.
    """
    import requests
    from io import BytesIO
    import urllib3

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    os.makedirs(folder, exist_ok=True)
    filename = sanitize_filename(filename)
    output_path = os.path.join(folder, filename)

    try:
        if image_bytes is not None:
            img = Image.open(BytesIO(image_bytes))
        elif str(url_or_path).startswith("http"):
            requester = session.get if session is not None else requests.get
            request_kwargs = {
                "verify": verify,
                "timeout": timeout,
            }
            if headers:
                request_kwargs["headers"] = headers
            resp = requester(url_or_path, **request_kwargs)
            resp.raise_for_status()
            img = Image.open(BytesIO(resp.content))
        else:
            img = Image.open(url_or_path)

        if img.mode != "RGB":
            img = img.convert("RGB")

        w, h = img.size

        if w < target_width:
            new_h = int(h * (target_width / w))
            img = img.resize((target_width, new_h), Image.LANCZOS)
            w, h = img.size

        if w > max_width:
            new_h = int(h * (max_width / w))
            img = img.resize((max_width, new_h), Image.LANCZOS)

        img.save(output_path, format="JPEG", quality=95)
        return os.path.abspath(output_path)

    except Exception as e:
        print(f"[ERROR] Could not process image: {url_or_path} ({e})")
        return None


def optimize_image(image_path, output_filename, folder, max_size_kb=50, initial_quality=85):
    """
    Optimiza una imagen garantizando que pese menos de 'max_size_kb' KB.
    Reduce la calidad progresivamente hasta lograrlo.
    """
    from io import BytesIO

    try:
        os.makedirs(folder, exist_ok=True)
        output_path = os.path.join(folder, sanitize_filename(output_filename))
        img = Image.open(image_path)

        if img.mode != "RGB":
            img = img.convert("RGB")

        quality = initial_quality
        buffer = BytesIO()

        while quality > 5:
            buffer.seek(0)
            buffer.truncate()
            img.save(buffer, format="JPEG", quality=quality, optimize=True)
            size_kb = len(buffer.getvalue()) / 1024
            if size_kb <= max_size_kb:
                break
            quality -= 5

        with open(output_path, "wb") as f:
            f.write(buffer.getvalue())

        return os.path.abspath(output_path)

    except Exception as e:
        print(f"[ERROR] Could not optimize image ({image_path}): {e}")
        return None


def normalize_for_instagram_blur(
    image_path,
    output_filename=None,
    folder=None,
    target_size=(1080, 1350),
    blur_radius=25,
    watermark_path=None,
    watermark_opacity=0.25,
    watermark_scale=0.6,
    watermark_position="center",
    watermark_margin=20,
    title_text=None,
    title_font_path=None,
    title_color=(255, 255, 255),
    title_stroke_color=(0, 0, 0),
    title_stroke_width=4,
    title_shadow_color=(0, 0, 0),
    title_shadow_offset=(3, 3),
    theme_gray_top=(35, 35, 35),
    theme_gray_bottom=(90, 90, 90),
):
    """
    Normaliza la imagen a 4:5 con:
    - Mitad superior: imagen principal (recorte tipo cover).
    - Mitad inferior: fondo con degradado gris y titulo en mayusculas.
    """
    try:
        if not os.path.exists(image_path):
            print(f"[ERROR] Image not found: {image_path}")
            return None

        if folder is None:
            folder = os.path.dirname(image_path)
        os.makedirs(folder, exist_ok=True)

        base_name = os.path.splitext(os.path.basename(image_path))[0]
        if not output_filename:
            output_filename = f"{base_name}_ig.jpg"
        output_path = os.path.join(folder, sanitize_filename(output_filename))

        target_w, target_h = target_size
        half_h = target_h // 2

        with Image.open(image_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")

            src_w, src_h = img.size

            bg = img.resize((target_w, target_h), Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=blur_radius))

            scale = max(target_w / src_w, half_h / src_h)
            fg_w = int(src_w * scale)
            fg_h = int(src_h * scale)
            fg = img.resize((fg_w, fg_h), Image.LANCZOS)
            left = max(0, (fg_w - target_w) // 2)
            top = max(0, (fg_h - half_h) // 2)
            fg = fg.crop((left, top, left + target_w, top + half_h))
            bg.paste(fg, (0, 0))

            grad = Image.new("RGB", (target_w, half_h), theme_gray_top)
            grad_draw = ImageDraw.Draw(grad)
            for y in range(half_h):
                t = y / max(1, half_h - 1)
                r = int(theme_gray_top[0] + (theme_gray_bottom[0] - theme_gray_top[0]) * t)
                g = int(theme_gray_top[1] + (theme_gray_bottom[1] - theme_gray_top[1]) * t)
                b = int(theme_gray_top[2] + (theme_gray_bottom[2] - theme_gray_top[2]) * t)
                grad_draw.line([(0, y), (target_w, y)], fill=(r, g, b))
            bg.paste(grad, (0, half_h))

            if title_text:
                draw = ImageDraw.Draw(bg)
                safe_text = title_text.upper().strip()
                pad_x = 50
                pad_y = 40
                max_width = target_w - (pad_x * 2)
                max_height = half_h - (pad_y * 2)
                font, lines, line_height = _fit_title_text(
                    draw,
                    safe_text,
                    title_font_path,
                    max_width,
                    max_height,
                    base_font_size=64,
                )
                total_height = line_height * len(lines)
                start_y = half_h + ((half_h - total_height) // 2)
                for line in lines:
                    line_w = draw.textbbox((0, 0), line, font=font)[2]
                    x = (target_w - line_w) // 2
                    y = start_y
                    if title_shadow_offset != (0, 0):
                        sx = x + title_shadow_offset[0]
                        sy = y + title_shadow_offset[1]
                        draw.text(
                            (sx, sy),
                            line,
                            font=font,
                            fill=title_shadow_color,
                            stroke_width=title_stroke_width,
                            stroke_fill=title_stroke_color,
                        )
                    draw.text(
                        (x, y),
                        line,
                        font=font,
                        fill=title_color,
                        stroke_width=title_stroke_width,
                        stroke_fill=title_stroke_color,
                    )
                    start_y += line_height

            if watermark_path and os.path.exists(watermark_path):
                try:
                    with Image.open(watermark_path) as wm:
                        if wm.mode != "RGBA":
                            wm = wm.convert("RGBA")

                        wm_w = int(target_w * watermark_scale)
                        wm_h = int(wm.size[1] * (wm_w / wm.size[0]))
                        wm = wm.resize((wm_w, wm_h), Image.LANCZOS)

                        if watermark_opacity < 1:
                            alpha = wm.split()[3]
                            alpha = alpha.point(lambda p: int(p * watermark_opacity))
                            wm.putalpha(alpha)

                        base_rgba = bg.convert("RGBA")
                        if watermark_position == "top_right":
                            wm_x = target_w - wm_w - watermark_margin
                            wm_y = watermark_margin
                        elif watermark_position == "top_left":
                            wm_x = watermark_margin
                            wm_y = watermark_margin
                        elif watermark_position == "bottom_right":
                            wm_x = target_w - wm_w - watermark_margin
                            wm_y = target_h - wm_h - watermark_margin
                        elif watermark_position == "bottom_left":
                            wm_x = watermark_margin
                            wm_y = target_h - wm_h - watermark_margin
                        else:
                            wm_x = (target_w - wm_w) // 2
                            wm_y = (target_h - wm_h) // 2
                        base_rgba.paste(wm, (wm_x, wm_y), wm)
                        bg = base_rgba.convert("RGB")
                except Exception as e:
                    print(f"[WARN] Watermark error: {e}")

            bg.save(output_path, format="JPEG", quality=90, subsampling=2)

        return os.path.abspath(output_path)
    except Exception as e:
        print(f"[ERROR] Could not normalize image with blur ({image_path}): {e}")
        return None


def normalize_for_instagram_safe_frame(
    image_path,
    output_filename=None,
    folder=None,
    target_size=(1080, 1350),
    blur_radius=28,
    background_dim=0.78,
):
    """
    Encaja una imagen en un lienzo 4:5 sin recortarla agresivamente.
    Usa fondo blur para mantener una relacion de aspecto valida para Instagram.
    """
    try:
        if not os.path.exists(image_path):
            print(f"[ERROR] Image not found: {image_path}")
            return None

        if folder is None:
            folder = os.path.dirname(image_path)
        os.makedirs(folder, exist_ok=True)

        base_name = os.path.splitext(os.path.basename(image_path))[0]
        if not output_filename:
            output_filename = f"{base_name}_ig_safe.jpg"
        output_path = os.path.join(folder, sanitize_filename(output_filename))

        target_w, target_h = target_size
        with Image.open(image_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")

            bg = img.resize((target_w, target_h), Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            if background_dim < 1:
                dim = Image.new("RGB", (target_w, target_h), (0, 0, 0))
                bg = Image.blend(dim, bg, background_dim)

            src_w, src_h = img.size
            scale = min(target_w / src_w, target_h / src_h)
            fg_w = max(1, int(src_w * scale))
            fg_h = max(1, int(src_h * scale))
            fg = img.resize((fg_w, fg_h), Image.LANCZOS)

            paste_x = (target_w - fg_w) // 2
            paste_y = (target_h - fg_h) // 2
            bg.paste(fg, (paste_x, paste_y))
            bg.save(output_path, format="JPEG", quality=92, subsampling=2)

        return os.path.abspath(output_path)
    except Exception as e:
        print(f"[ERROR] Could not normalize image with safe frame ({image_path}): {e}")
        return None


def _load_title_font(font_path, font_size):
    """Carga fuente TrueType o fallback."""
    try:
        if font_path and os.path.exists(font_path):
            return ImageFont.truetype(font_path, font_size)
    except Exception:
        pass
    try:
        return ImageFont.truetype("arial.ttf", font_size)
    except Exception:
        return ImageFont.load_default()


def _wrap_text(draw, text, font, max_width):
    """Divide texto en líneas según ancho máximo."""
    words = text.split()
    if not words:
        return []
    lines = []
    current = words[0]
    for word in words[1:]:
        test_line = f"{current} {word}"
        if draw.textbbox((0, 0), test_line, font=font)[2] <= max_width:
            current = test_line
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _fit_title_text(draw, text, font_path, max_width, max_height, base_font_size=84):
    """Ajusta tamaño de fuente para que el texto quepa en el espacio disponible."""
    font_size = base_font_size
    while font_size > 10:
        font = _load_title_font(font_path, font_size)
        lines = _wrap_text(draw, text, font, max_width)
        line_height = draw.textbbox((0, 0), "Ag", font=font)[3]
        total_height = line_height * len(lines)
        if lines and total_height <= max_height:
            return font, lines, line_height
        font_size -= 2
    font = _load_title_font(font_path, 10)
    lines = _wrap_text(draw, text, font, max_width)
    line_height = draw.textbbox((0, 0), "Ag", font=font)[3]
    return font, lines, line_height

def normalize_for_instagram_news_card(
    image_path,
    output_filename=None,
    folder=None,
    target_size=(1080, 1350),
    title_text=None,
    corner_logo_path=None,
    slide_icon_path=None,
    slide_icon_tint=(237, 22, 102),
    slide_icon_offset_right=140,
    center_logo_path=None,
    footer_logo_path=None,
    title_font_path=None,
    title_color=(255, 255, 255),
    title_shadow_offset=(0, 3),
    title_shadow_color=(0, 0, 0),
    top_color=(45, 45, 45),
    bottom_color=(45, 45, 45),
    connector_fade_alpha=250,
    top_fade_alpha=180,
    connector_fade_color=(20, 20, 20),
    top_fade_color=(20, 20, 20),
    footer_logo_scale=0.6,
    footer_logo_margin=30,
):
    """
    Card 4:5 con:
    - Mitad superior con imagen tipo cover sobre blur (sin recorte visible).
    - Mitad inferior rosa solido.
    - Degradado intenso rosa->transparente para conectar ambas mitades.
    - Logo cuadrado chico arriba a la derecha.
    - Logo principal centrado en la mitad exacta.
    - Titulo inferior centrado, blanco con borde negro y sombra.
    """
    try:
        if not os.path.exists(image_path):
            print(f"[ERROR] Image not found: {image_path}")
            return None

        if folder is None:
            folder = os.path.dirname(image_path)
        os.makedirs(folder, exist_ok=True)

        base_name = os.path.splitext(os.path.basename(image_path))[0]
        if not output_filename:
            output_filename = f"{base_name}_news.jpg"
        output_path = os.path.join(folder, sanitize_filename(output_filename))

        target_w, target_h = target_size
        top_h = int(target_h * 0.55)
        bottom_h = target_h - top_h

        with Image.open(image_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")

            canvas = Image.new("RGB", (target_w, target_h), (255, 255, 255))
            bg = img.resize((target_w, target_h), Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
            canvas.paste(bg, (0, 0))

            padding = 20
            area_w = target_w
            area_h = top_h - (padding * 2)
            src_w, src_h = img.size
            scale = area_w / src_w
            new_w = int(src_w * scale)
            new_h = int(src_h * scale)
            resized = img.resize((new_w, new_h), Image.LANCZOS)
            if new_h > area_h:
                crop_top = (new_h - area_h) // 2
                resized = resized.crop((0, crop_top, new_w, crop_top + area_h))
                new_h = area_h
            paste_x = (target_w - new_w) // 2
            paste_y = padding + ((area_h - new_h) // 2)
            canvas.paste(resized, (paste_x, paste_y))

            bottom_panel = Image.new("RGBA", (target_w, bottom_h), bottom_color + (255,))
            noise = Image.effect_noise((target_w, bottom_h), 50).convert("L")
            noise = noise.point(lambda p: 90 + (p - 128) * 0.6)
            noise_rgba = Image.merge("RGBA", (noise, noise, noise, noise.point(lambda p: 95)))
            bottom_panel = Image.alpha_composite(bottom_panel, noise_rgba)
            border_draw = ImageDraw.Draw(bottom_panel)
            border_thickness = 8
            border_draw.rectangle(
                [0, 0, target_w, border_thickness],
                fill=(237, 22, 102, 200),
            )
            canvas_rgba = canvas.convert("RGBA")
            canvas_rgba.alpha_composite(bottom_panel, dest=(0, top_h))
            canvas = canvas_rgba.convert("RGB")

            connector_h = int(top_h * 0.25)
            connector = Image.new("RGBA", (target_w, connector_h), (0, 0, 0, 0))
            connector_draw = ImageDraw.Draw(connector)
            for y in range(connector_h):
                t = y / max(1, connector_h - 1)
                alpha = int(connector_fade_alpha * t)
                color = (connector_fade_color[0], connector_fade_color[1], connector_fade_color[2], alpha)
                connector_draw.line([(0, y), (target_w, y)], fill=color)
            canvas_rgba = canvas.convert("RGBA")
            canvas_rgba.alpha_composite(connector, dest=(0, top_h - connector_h))
            canvas = canvas_rgba.convert("RGB")

            top_fade_h = 100
            top_fade = Image.new("RGBA", (target_w, top_fade_h), (0, 0, 0, 0))
            top_fade_draw = ImageDraw.Draw(top_fade)
            for y in range(top_fade_h):
                t = y / max(1, top_fade_h - 1)
                alpha = int(top_fade_alpha * (1 - t))
                color = (top_fade_color[0], top_fade_color[1], top_fade_color[2], alpha)
                top_fade_draw.line([(0, y), (target_w, y)], fill=color)
            canvas_rgba = canvas.convert("RGBA")
            canvas_rgba.alpha_composite(top_fade, dest=(0, 0))
            canvas = canvas_rgba.convert("RGB")

        if corner_logo_path and os.path.exists(corner_logo_path):
            try:
                with Image.open(corner_logo_path) as logo:
                    if logo.mode != "RGBA":
                        logo = logo.convert("RGBA")
                    logo_size = 90
                    logo_h = int(logo.size[1] * (logo_size / logo.size[0]))
                    logo = logo.resize((logo_size, logo_h), Image.LANCZOS)
                    logo_x = 30
                    logo_y = 45
                    canvas_rgba = canvas.convert("RGBA")
                    canvas_rgba.paste(logo, (logo_x, logo_y), logo)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Corner logo error: {e}")

        if slide_icon_path and os.path.exists(slide_icon_path):
            try:
                with Image.open(slide_icon_path) as icon:
                    if icon.mode != "RGBA":
                        icon = icon.convert("RGBA")
                    icon_size = 120
                    icon_h = int(icon.size[1] * (icon_size / icon.size[0]))
                    icon = icon.resize((icon_size, icon_h), Image.LANCZOS)
                    if slide_icon_tint:
                        tint = Image.new("RGBA", icon.size, slide_icon_tint + (255,))
                        alpha = icon.split()[3]
                        tint.putalpha(alpha)
                        icon = tint
                    icon_x = target_w - icon_size - slide_icon_offset_right
                    icon_y = 30
                    canvas_rgba = canvas.convert("RGBA")
                    canvas_rgba.paste(icon, (icon_x, icon_y), icon)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Slide icon error: {e}")

        if center_logo_path and os.path.exists(center_logo_path):
            try:
                with Image.open(center_logo_path) as logo:
                    if logo.mode != "RGBA":
                        logo = logo.convert("RGBA")
                    logo_h = 70
                    logo_w = int(logo.size[0] * (logo_h / logo.size[1]))
                    logo = logo.resize((logo_w, logo_h), Image.LANCZOS)
                    logo_x = (target_w - logo_w) // 2
                    logo_y = (target_h - logo_h) // 2 + 20
                    canvas_rgba = canvas.convert("RGBA")
                    canvas_rgba.paste(logo, (logo_x, logo_y), logo)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Center logo error: {e}")

        if footer_logo_path and os.path.exists(footer_logo_path):
            try:
                with Image.open(footer_logo_path) as footer_logo:
                    if footer_logo.mode != "RGBA":
                        footer_logo = footer_logo.convert("RGBA")
                    footer_w = int(target_w * footer_logo_scale)
                    footer_h = int(footer_logo.size[1] * (footer_w / footer_logo.size[0]))
                    footer_logo = footer_logo.resize((footer_w, footer_h), Image.LANCZOS)
                    footer_x = (target_w - footer_w) // 2
                    footer_y = target_h - footer_h - (footer_logo_margin - 15)
                    canvas_rgba = canvas.convert("RGBA")
                    footer_bg_margin = 12
                    footer_bg = Image.new(
                        "RGBA",
                        (target_w, footer_h + (footer_bg_margin * 2)),
                        (237, 22, 102, 255),
                    )
                    canvas_rgba.alpha_composite(footer_bg, dest=(0, target_h - footer_bg.size[1]))
                    canvas_rgba.paste(footer_logo, (footer_x, footer_y), footer_logo)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Footer logo error: {e}")

        if title_text:
            draw = ImageDraw.Draw(canvas)
            safe_text = title_text.upper().strip()
            title_padding_x = 70
            title_padding_top = 20
            title_padding_bottom = 100
            title_max_w = target_w - (title_padding_x * 2)
            title_max_h = bottom_h - (title_padding_top + title_padding_bottom)
            font, lines, line_height = _fit_title_text(
                draw,
                safe_text,
                title_font_path,
                title_max_w,
                title_max_h,
                base_font_size=112,
            )
            total_height = line_height * len(lines)
            start_y = top_h + title_padding_top + ((title_max_h - total_height) // 2)
            for line in lines:
                line_w = draw.textbbox((0, 0), line, font=font)[2]
                x = (target_w - line_w) // 2
                y = start_y
                if title_shadow_offset and title_shadow_offset != (0, 0):
                    sx = x + title_shadow_offset[0]
                    sy = y + title_shadow_offset[1]
                    draw.text(
                        (sx, sy),
                        line,
                        font=font,
                        fill=title_shadow_color,
                        stroke_width=4,
                        stroke_fill=(0, 0, 0),
                    )
                draw.text(
                    (x, y),
                    line,
                    font=font,
                    fill=title_color,
                    stroke_width=4,
                    stroke_fill=(0, 0, 0),
                )
                start_y += line_height

        canvas.save(output_path, format="JPEG", quality=92, subsampling=2)
        return os.path.abspath(output_path)

    except Exception as e:
        print(f"[ERROR] Could not create news card ({image_path}): {e}")
        return None


def normalize_for_instagram_pink_card(*args, **kwargs):
    return normalize_for_instagram_news_card(*args, **kwargs)


def normalize_for_instagram_carousel_secondary(
    image_path,
    output_filename=None,
    folder=None,
    target_size=(1080, 1350),
    corner_logo_path=None,
    corner_logo_size=90,
    corner_logo_margin=30,
    bottom_logo_path=None,
    bottom_logo_height=90,
    bottom_logo_margin=40,
    blur_radius=22,
):
    """
    Normaliza la imagen a 4:5 con fondo blur y logos:
    - Logo cuadrado en esquina superior derecha.
    - Logo HolaSalta centrado abajo.
    """
    try:
        if not os.path.exists(image_path):
            print(f"[ERROR] Image not found: {image_path}")
            return None

        if folder is None:
            folder = os.path.dirname(image_path)
        os.makedirs(folder, exist_ok=True)

        base_name = os.path.splitext(os.path.basename(image_path))[0]
        if not output_filename:
            output_filename = f"{base_name}_ig.jpg"
        output_path = os.path.join(folder, sanitize_filename(output_filename))

        target_w, target_h = target_size

        with Image.open(image_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")

            bg = img.resize((target_w, target_h), Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=blur_radius))

            src_w, src_h = img.size
            scale = min(target_w / src_w, target_h / src_h)
            new_w = int(src_w * scale)
            new_h = int(src_h * scale)
            resized = img.resize((new_w, new_h), Image.LANCZOS)
            offset = ((target_w - new_w) // 2, (target_h - new_h) // 2)

            bg.paste(resized, offset)
            canvas = bg

        if corner_logo_path and os.path.exists(corner_logo_path):
            try:
                with Image.open(corner_logo_path) as logo:
                    if logo.mode != "RGBA":
                        logo = logo.convert("RGBA")
                    logo_h = int(logo.size[1] * (corner_logo_size / logo.size[0]))
                    logo = logo.resize((corner_logo_size, logo_h), Image.LANCZOS)
                    logo_x = target_w - corner_logo_size - corner_logo_margin
                    logo_y = corner_logo_margin
                    canvas_rgba = canvas.convert("RGBA")
                    canvas_rgba.paste(logo, (logo_x, logo_y), logo)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Corner logo error: {e}")

        if bottom_logo_path and os.path.exists(bottom_logo_path):
            try:
                with Image.open(bottom_logo_path) as logo:
                    if logo.mode != "RGBA":
                        logo = logo.convert("RGBA")
                    logo_w = int(logo.size[0] * (bottom_logo_height / logo.size[1]))
                    logo = logo.resize((logo_w, bottom_logo_height), Image.LANCZOS)
                    logo_x = (target_w - logo_w) // 2
                    logo_y = target_h - bottom_logo_height - bottom_logo_margin
                    canvas_rgba = canvas.convert("RGBA")
                    canvas_rgba.paste(logo, (logo_x, logo_y), logo)
                    canvas = canvas_rgba.convert("RGB")
            except Exception as e:
                print(f"[WARN] Bottom logo error: {e}")

        canvas.save(output_path, format="JPEG", quality=92, subsampling=2)
        return os.path.abspath(output_path)

    except Exception as e:
        print(f"[ERROR] Could not create carousel secondary ({image_path}): {e}")
        return None
