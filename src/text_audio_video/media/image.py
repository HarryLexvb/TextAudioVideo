"""Background crop and scene preparation; no UI dependency."""
import numpy as np
from PIL import Image
from ..config import TARGET_RATIO_W, TARGET_RATIO_H, TALL_RAM_WARN_MB
from ..infrastructure.diagnostics import report

def fit_to_vertical(img: Image.Image, ratio_w: int = TARGET_RATIO_W,
                     ratio_h: int = TARGET_RATIO_H) -> Image.Image:
    """
    Recorta `img` centrado al aspect ratio ratio_w:ratio_h (por defecto 9:16).
    Acepta cualquier formato de entrada (16:9, 1:1, 4:3, 9:16 ya correcto, …)
    y siempre devuelve una imagen en el ratio de salida del video.
    No reescala: sólo recorta el sobrante, así no se pierde nitidez.
    """
    w, h = img.size
    target = ratio_w / ratio_h
    current = w / h

    if abs(current - target) < 1e-6:
        return img

    if current > target:
        # Más ancha de lo necesario → recorta los lados.
        new_w = round(h * target)
        x0 = (w - new_w) // 2
        return img.crop((x0, 0, x0 + new_w, h))
    else:
        # Más alta de lo necesario → recorta arriba/abajo.
        new_h = round(w / target)
        y0 = (h - new_h) // 2
        return img.crop((0, y0, w, y0 + new_h))

def build_scene(bg: Image.Image, text_col: Image.Image,
                auto_confirm: bool = False, confirm=None) -> dict:
    """
    Prepara estructuras para render frame a frame.

    ARQUITECTURA — FONDO FIJO GARANTIZADO
    ══════════════════════════════════════
    Guarda el fondo y el texto SEPARADOS.

      bg_f32  : float32  H×W×3    — fondo original, NUNCA se corta
      txt_pre : float32  col_h×W×3 — texto × alpha (premultiplicado)
      txt_1ma : float32  col_h×W×1 — (1 - alpha) del texto

    Por frame:
        frame = bg_f32 × txt_1ma[top:top+H]  +  txt_pre[top:top+H]
        bg_f32 entra COMPLETO → el fondo NO se mueve nunca.

    Para el modo sin audio (FFmpeg-interno) también se produce
    tall_u8 construido correctamente con fondo fijo por bloques.

    `auto_confirm`: si el uso de RAM supera el umbral, en vez de
    preguntar por consola (modo manual interactivo) simplemente avisa
    y continúa — usado por el modo automatizado, que no debe bloquearse
    esperando input durante un batch.
    """
    W, H   = bg.size
    col_h  = text_col.size[1]

    ram_mb = (col_h * W * 4 * 4) / (1024 ** 2)   # txt_pre + txt_1ma float32
    report(f"  Texto tall: {col_h}×{W}px (~{ram_mb:.0f} MB) | fondo fijo: {H}×{W}px")

    if ram_mb > TALL_RAM_WARN_MB:
        report(f"  ⚠  Arrays de texto usarán ~{ram_mb:.0f} MB de RAM.")
        if auto_confirm:
            report("  ℹ  Modo automatizado: continuando sin confirmación.")
        elif confirm is None or not confirm(ram_mb):
            raise ValueError("Scene exceeds memory confirmation threshold")

    # Fondo fijo: float32 H×W×3
    bg_f32 = np.ascontiguousarray(
        np.array(bg.convert("RGB"), dtype=np.float32))

    # Texto: precomputar alpha y RGB premultiplicado
    col_np  = np.array(text_col, dtype=np.float32)       # col_h×W×4
    alpha   = col_np[:, :, 3:4] / 255.0
    txt_pre = np.ascontiguousarray(col_np[:, :, :3] * alpha)   # col_h×W×3
    txt_1ma = np.ascontiguousarray(1.0 - alpha)                # col_h×W×1
    del col_np, alpha

    report(f"  ✔  Escena preparada. Fondo fijo {H}px, texto tall {col_h}px.")
    return dict(
        bg_f32  = bg_f32,
        txt_pre = txt_pre,
        txt_1ma = txt_1ma,
        col_h   = col_h,
    )
