"""Text rasterization extracted without changing the glyph/outline algorithm."""
import math
import re
import os
import logging
from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter
from ..config import FONT_RATIO, LINE_RATIO, PARA_RATIO, MARGIN_FRAC, TEXT_COLOR, TEXT_STROKE_WIDTH, TEXT_OUTLINE_INNER_COLOR, TEXT_OUTLINE_OUTER_COLOR, TEXT_OUTLINE_OUTER_ALPHA, TEXT_OUTLINE_INNER_RATIO, TEXT_OUTLINE_TOTAL_RATIO, TEXT_OUTLINE_FEATHER_RATIO, PROJECT_FONT
from ..infrastructure.diagnostics import report
logger = logging.getLogger(__name__)

def load_font(size, font_path=None):
    """Usa `font_path` si se indica (selector manual .ttf/.otf); si no, la
    fuente propia del proyecto (font/); si falta, cae a fuentes del
    sistema y, en último caso, descarga DejaVu."""
    if font_path:
        try:
            return ImageFont.truetype(str(font_path), size)
        except Exception as exc:
            report(f"  ⚠  No se pudo cargar la fuente solicitada ({type(exc).__name__}); "
                  f"usando la fuente del proyecto.")

    if PROJECT_FONT.is_file():
        try:
            return ImageFont.truetype(str(PROJECT_FONT), size)
        except Exception as exc:
            logger.debug("Could not load project font: %s", exc)

    candidates = [
        # Linux
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        # macOS
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        # Windows
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception as exc:
                logger.debug("Could not load font candidate %s: %s", p, exc)

    raise FileNotFoundError("No usable font found; restore bundled assets/font.")


def outline_widths_px(font_size: int) -> tuple:
    """
    Grosor del borde derivado de font_size (responsive, no fijo).
    Devuelve (inner_width, total_width):
      inner_width  = grosor CONTINUO (float) del núcleo oscuro. No se
                      redondea: build_text_column logra ese grosor
                      intermedio mezclando (alpha blend) dos dilataciones
                      enteras consecutivas, así que el valor real usado
                      para medir wrapping/protección de bordes es este
                      float, no un entero redondeado de más o de menos.
      total_width  = límite ENTERO exterior del anillo gris (el anillo se
                      construye con pasadas completas de MaxFilter).
    """
    inner_width = max(1.0, font_size * TEXT_OUTLINE_INNER_RATIO)
    hi          = math.floor(inner_width) + 1
    total_width = max(hi, round(font_size * TEXT_OUTLINE_TOTAL_RATIO))
    return inner_width, total_width

def split_paragraphs(text: str) -> list:
    blocks = re.split(r'\n\s*\n', text.strip())
    return [b.replace('\n', ' ').strip() for b in blocks if b.strip()]

def wrap_to_lines(paragraphs: list, font, max_px: int, inner_outline_width: float) -> list:
    """
    Ajusta el texto al ancho máximo en píxeles.
    Devuelve lista de strings; '' marca separación entre párrafos.
    """
    result = []
    dummy  = Image.new("RGB", (1, 1))
    draw   = ImageDraw.Draw(dummy)

    for idx, para in enumerate(paragraphs):
        words, buf = para.split(), []
        for word in words:
            test = ' '.join(buf + [word])
            # El wrapping mide el ancho TIPOGRÁFICO real: glifo + engrosado
            # blanco + inner dark outline (la parte con presencia visual
            # sustancial). El anillo gris exterior y su feather son un
            # EFECTO VISUAL de 1-2px que puede sobresalir levemente del
            # margen sin causar clipping perceptible — deliberadamente NO
            # se incluyen aquí para no forzar saltos de línea innecesarios
            # (ver protección de bordes en build_text_column).
            bbox = draw.textbbox((0, 0), test, font=font,
                                 stroke_width=TEXT_STROKE_WIDTH + inner_outline_width)
            w    = bbox[2] - bbox[0]
            if w > max_px and buf:
                result.append(' '.join(buf))
                buf = [word]
            else:
                buf.append(word)
        if buf:
            result.append(' '.join(buf))
        if idx < len(paragraphs) - 1:
            result.append('')
    return result

def build_text_column(lines: list, W: int, H: int,
                      font, line_h: int, para_gap: int,
                      font_size: int) -> tuple:
    """
    Devuelve (col_RGBA: Image, y_centers: list[int]).
    col_RGBA tiene fondo transparente; el texto lleva contorno de dos zonas
    (núcleo oscuro + anillo gris de transición).
    y_centers[i] = coord Y del centro de la línea i (solo líneas con texto).
    """
    PAD = H // 2
    # ── Calcular altura total ────────────────────────────────────
    y = PAD
    y_centers = []
    for line in lines:
        if line == '':
            y += para_gap
        else:
            y_centers.append(y + line_h // 2)
            y += line_h
    total_h = y + PAD

    # ── Grosores responsive (proporcionales a font_size, no px fijos) ──
    # Se calculan ANTES de dibujar el texto porque `edge_pad` (protección de
    # bordes) los necesita al centrar cada línea.
    #
    # inner_width_f es CONTINUO (p.ej. 1.30px): lo partimos en `lo` pasadas
    # completas de MaxFilter + una pasada extra `hi` (lo+1), y más abajo se
    # mezclan (alpha blend) ponderadas por `frac` para lograr un grosor
    # percibido intermedio entre lo y hi píxeles duros, sin saltar de golpe
    # de un entero al siguiente.
    inner_width_f, total_width = outline_widths_px(font_size)
    inner_lo = int(math.floor(inner_width_f))          # pasadas completas, >=1
    inner_hi = inner_lo + 1                             # una pasada más
    inner_frac = inner_width_f - inner_lo               # peso del blend, en [0,1)
    feather_radius = min(0.50, max(0.20, font_size * TEXT_OUTLINE_FEATHER_RATIO))

    # Colchón de seguridad = cuánto puede sobresalir el efecto visual (anillo
    # gris + su feather) más allá del ancho tipográfico usado en el wrapping.
    # El wrapping SOLO reserva espacio para inner_width (ver wrap_to_lines),
    # así que aquí verificamos que ese sobrante no produzca clipping real
    # contra los bordes del frame (0, W). No re-centra nada en el caso normal
    # (los márgenes ya son mucho mayores que 1-2px) — solo actúa si una línea
    # realmente llegara a tocar el borde del frame.
    edge_pad = total_width + math.ceil(feather_radius)

    # ── Capa de texto blanco puro (sin borde todavía) ──────────
    txt_layer = Image.new("RGBA", (W, total_h), (0, 0, 0, 0))
    draw      = ImageDraw.Draw(txt_layer)
    y         = PAD
    for line in lines:
        if line == '':
            y += para_gap
            continue
        bbox = draw.textbbox((0, 0), line, font=font,
                             stroke_width=TEXT_STROKE_WIDTH)
        tw   = bbox[2] - bbox[0]
        x    = (W - tw) // 2 - bbox[0]
        # Protección de bordes: si el anillo gris + feather fuera a
        # sobresalir del frame, desplazamos x lo mínimo necesario (no afecta
        # al caso normal, donde el margen ya excede edge_pad de sobra).
        x = max(x, edge_pad - bbox[0])
        x = min(x, W - edge_pad - bbox[2])
        draw.text((x, y), line, font=font, fill=(*TEXT_COLOR, 255),
                  stroke_width=TEXT_STROKE_WIDTH,
                  stroke_fill=(*TEXT_COLOR, 255))
        y += line_h

    # ── Dilatación morfológica del alfa → dos expansiones independientes ──
    # Cada pase de MaxFilter dilata 1px de forma pareja en todas direcciones,
    # por eso el resultado es un outline tipo CapCut y no una sombra offset.
    a = txt_layer.split()[3]

    alpha_lo = a
    for _ in range(inner_lo):
        alpha_lo = alpha_lo.filter(ImageFilter.MaxFilter(3))
    alpha_hi = alpha_lo.filter(ImageFilter.MaxFilter(3))   # una pasada más

    # Grosor sub-píxel del núcleo oscuro: mezcla lineal entre la máscara de
    # `inner_lo` pasadas y la de `inner_hi` pasadas. frac=0 → igual que antes
    # (solo inner_lo, sin mezcla); frac cercano a 1 → casi tan grueso como
    # inner_hi. Así conseguimos p.ej. "1.3px" sin saltar de 1px a 2px duros.
    inner_alpha = (Image.blend(alpha_lo, alpha_hi, inner_frac)
                   if inner_frac > 0 else alpha_lo)

    outer_alpha = alpha_hi
    for _ in range(total_width - inner_hi):
        outer_alpha = outer_alpha.filter(ImageFilter.MaxFilter(3))

    # Anillo exterior = expansión total MENOS el núcleo interior (ya con su
    # blend sub-píxel aplicado). Así el gris solo ocupa lo que el núcleo no
    # cubre — si el blend crece (más negro), el anillo automáticamente cede
    # ese espacio (menos gris) sin que el alcance TOTAL del borde aumente,
    # nunca pinta el interior del núcleo oscuro ni el interior de las letras
    # (resta con clamp a 0).
    outer_ring_alpha = ImageChops.subtract(outer_alpha, inner_alpha)

    # Opacidad del anillo gris (nunca 100%, para que quede como transición
    # y no como una segunda masa sólida) + feather mínimo para quitarle el
    # borde digital duro sin producir glow.
    outer_ring_alpha = outer_ring_alpha.point(
        lambda v: (v * TEXT_OUTLINE_OUTER_ALPHA) // 255
    )
    outer_ring_alpha = outer_ring_alpha.filter(ImageFilter.GaussianBlur(feather_radius))

    # Capa del núcleo oscuro (inner) y capa del anillo gris (outer)
    inner_layer = Image.new("RGBA", (W, total_h), (*TEXT_OUTLINE_INNER_COLOR, 0))
    inner_layer.putalpha(inner_alpha)

    outer_layer = Image.new("RGBA", (W, total_h), (*TEXT_OUTLINE_OUTER_COLOR, 0))
    outer_layer.putalpha(outer_ring_alpha)

    # Componer: anillo gris (más afuera) → núcleo oscuro → texto blanco
    result = Image.new("RGBA", (W, total_h), (0, 0, 0, 0))
    result = Image.alpha_composite(result, outer_layer)
    result = Image.alpha_composite(result, inner_layer)
    result = Image.alpha_composite(result, txt_layer)

    return result, y_centers

def build_text_assets(raw_text: str, W: int, H: int, font_path=None) -> dict:
    """
    Calcula tipografía, wrapping y construye la columna de texto (con su
    contorno de dos zonas) para una resolución W×H dada. No depende de la
    imagen de fondo ni del audio, así que el modo automatizado la calcula
    una sola vez y la reutiliza en todos los videos del batch (mismo texto,
    misma fuente, misma resolución en los cuatro).

    Lanza RuntimeError si el texto queda vacío tras el wrapping.
    """
    font_size = max(12, int(H * FONT_RATIO))
    line_h    = int(font_size * LINE_RATIO)
    para_gap  = int(line_h * PARA_RATIO)
    margin    = int(W * MARGIN_FRAC)
    max_tw    = W - 2 * margin

    font = load_font(font_size, font_path)
    inner_outline_w, total_outline_w = outline_widths_px(font_size)

    paragraphs = split_paragraphs(raw_text)

    # El wrapping solo reserva espacio para el inner outline (presencia
    # visual sustancial); el anillo gris exterior es un efecto de 1-2px que
    # no debe forzar saltos de línea adicionales (ver wrap_to_lines).
    wrapped       = wrap_to_lines(paragraphs, font, max_tw, inner_outline_w)
    content_lines = [line for line in wrapped if line]
    if not content_lines:
        raise RuntimeError("No se encontró texto para renderizar.")

    text_col, y_centers = build_text_column(
        wrapped, W, H, font, line_h, para_gap, font_size
    )

    return dict(
        font=font, font_size=font_size, line_h=line_h, margin=margin,
        max_tw=max_tw, inner_outline_w=inner_outline_w,
        total_outline_w=total_outline_w, paragraphs=paragraphs,
        wrapped=wrapped, content_lines=content_lines,
        text_col=text_col, y_centers=y_centers,
    )
