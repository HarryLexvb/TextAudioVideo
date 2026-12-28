"""Preserved render algorithms, injected media tools and explicit cancellation."""
import logging
import math
import shutil
import subprocess
import threading
import time
from pathlib import Path
import numpy as np
from PIL import Image
from ..config import FPS, SYNC_OFFSET_SEC
from ..infrastructure.filesystem import _new_temp_path
from ..infrastructure.diagnostics import report
from ..domain.execution import checkpoint, current_execution
from .image import build_scene
from .timing import align_to_lines, estimate_timestamps
logger = logging.getLogger(__name__)
try:
    import numexpr as _ne
    _NE = True
except ImportError:
    _NE = False

def _composite_frame(bg_f32, txt_1ma, txt_pre, top, H, out_f32, out_u8):
    """
    Calcula un frame: bg*(1-alpha) + txt_premult.
    Usa numexpr si está disponible (multi-core), si no NumPy puro.
    Escribe el resultado en out_u8 (sin alloc).
    FONDO FIJO: bg_f32 se usa siempre completo (sin slice).
    """
    a_sl  = txt_1ma[top: top + H]   # H×W×1 view
    rgb_sl = txt_pre[top: top + H]  # H×W×3 view
    if _NE:
        # numexpr fuse los 3 ops en un solo pase multi-core
        _ne.evaluate("bg_f32 * a_sl + rgb_sl", out=out_f32)
    else:
        np.multiply(bg_f32, a_sl,   out=out_f32)
        np.add(out_f32,    rgb_sl,  out=out_f32)
    np.copyto(out_u8, out_f32, casting="unsafe")

def _ffmpeg_failure(returncode: int, err_log: Path) -> RuntimeError:
    """Error carrying the last 60 lines of FFmpeg output; read before the log is deleted."""
    text = err_log.read_text(errors="replace") if err_log.exists() else ""
    lines = [line for line in text.splitlines() if line.strip()]
    tail = "\n".join(lines[-60:]) if lines else "(sin salida)"
    return RuntimeError(
        f"FFmpeg terminó con código {returncode}.\n" + "─" * 60 + f"\n{tail}\n" + "─" * 60
    )


class VideoPipeline:
    def __init__(self, tools):
        self.tools = tools

    def render_ffmpeg_internal(self, scene: np.ndarray, W: int, H: int,
                               duration: float, fps: int,
                               codec: str, codec_flags: list,
                               out_path: str,
                               vaapi: bool = False,
                               job_id: str | None = None):
        """
        Renderiza el scroll 100% dentro de FFmpeg.
        scene: ndarray RGB contiguo (tall_h × W × 3).
        """
        tall_h = scene.shape[0]
        if W % 2 != 0 or H % 2 != 0:
            raise RuntimeError(f"Dimensiones impares {W}×{H}. x264 requiere pares.")
    
        # Distancia total que puede desplazarse el scroll
        max_scroll = tall_h - H
    
        # Velocidad en px/s
        pps = max_scroll / max(duration - 1.5 - 2.0, 1.0)
    
        # Expresión crop: y va de 0 a max_scroll
        scroll_expr = (
            f"min(max(0,({pps:.4f}*(t-1.5))),{max_scroll})"
        )
        vf = f"crop={W}:{H}:0:'{scroll_expr}',fps={fps}"
    
        tmp_png  = _new_temp_path("text-audio-video-scene-", ".png")
        tmp_mp4  = _new_temp_path("text-audio-video-output-", ".mp4")
        err_log  = _new_temp_path("text-audio-video-ffmpeg-", ".log")
    
        report("  Guardando imagen tall en disco …", end="", flush=True)
        t0 = time.time()
        Image.fromarray(scene, mode="RGB").save(str(tmp_png), format="PNG",
                                                compress_level=1)
        report(f" ✔  ({time.time()-t0:.1f}s, {tmp_png.stat().st_size//1024//1024} MB)")
    
        cmd = [self.tools.ffmpeg.binary, "-y",
               "-loop", "1", "-i", str(tmp_png),
               "-vf", vf,
               "-t", str(duration)]
    
        if vaapi:
            cmd = [self.tools.ffmpeg.binary, "-y",
                   "-vaapi_device", "/dev/dri/renderD128",
                   "-loop", "1", "-i", str(tmp_png),
                   "-vf", f"{vf},format=nv12,hwupload",
                   "-t", str(duration)]
    
        cmd += ["-c:v", codec] + codec_flags + ["-pix_fmt", "yuv420p", str(tmp_mp4)]
    
        report(f"\n🎬  Renderizando con FFmpeg ({codec}, filtro crop interno) …")
        t0 = time.time()
        with open(err_log, "wb") as ferr:
            ret = self.tools.ffmpeg.run_progress(
                cmd[1:],
                job_id=job_id or f"internal:{out_path}",
                duration=duration,
                stderr=ferr,
            )
        checkpoint()
        elapsed = time.time() - t0
    
        if ret.returncode != 0:
            failure = _ffmpeg_failure(ret.returncode, err_log)
            tmp_png.unlink(missing_ok=True)
            tmp_mp4.unlink(missing_ok=True)
            err_log.unlink(missing_ok=True)
            raise failure
    
        shutil.move(str(tmp_mp4), out_path)
        tmp_png.unlink(missing_ok=True)
        err_log.unlink(missing_ok=True)
    
        report(f"  ✔  Listo en {elapsed:.1f}s")

    def render_slice_loop(self, scene: dict, W: int, H: int,
                          y_centers: list, times: list,
                          duration: float, fps: int,
                          codec: str, codec_flags: list,
                          out_path: str, audio_path: str = None,
                          vaapi: bool = False,
                          job_id: str | None = None):
        """
        Genera video frame a frame.
        FONDO FIJO garantizado: bg_f32 se usa completo en cada frame.
        Solo los slices de txt_1ma y txt_pre cambian según el scroll.
        Double-buffer threading: compute y pipe se solapan.
        """
        bg_f32  = scene["bg_f32"]    # H×W×3  float32 — FIJO siempre
        txt_pre = scene["txt_pre"]   # col_h×W×3 float32 — rgb×alpha
        txt_1ma = scene["txt_1ma"]   # col_h×W×1 float32 — (1-alpha)
        col_h   = scene["col_h"]
    
        accel = "numexpr" if _NE else "NumPy"
        report(f"  Motor de composite: {accel}")
    
        n_total = int(math.ceil(duration * fps))
        t_arr   = np.array(times,     dtype=np.float64)
        y_arr   = np.array(y_centers, dtype=np.float64)
    
        tmp     = _new_temp_path("text-audio-video-render-", ".mp4")
        err_log = _new_temp_path("text-audio-video-ffmpeg-", ".log")
    
        if W % 2 != 0 or H % 2 != 0:
            raise RuntimeError(f"Dimensiones impares {W}×{H}. x264 requiere pares.")
    
        # ── Doble buffer: dos pares (float32, uint8) para ping-pong ──
        bufs = [
            (np.empty((H, W, 3), dtype=np.float32), np.empty((H, W, 3), dtype=np.uint8)),
            (np.empty((H, W, 3), dtype=np.float32), np.empty((H, W, 3), dtype=np.uint8)),
        ]
    
        # ── Precalcular tops para todos los frames ───────────────────
        # Evita np.interp dentro del loop de threading
        ts      = np.arange(n_total, dtype=np.float64) / fps
        centers = np.interp(ts, t_arr, y_arr)
        tops    = np.clip((centers - H / 2).astype(np.int32), 0, col_h - H)
    
        # ── Comando FFmpeg ───────────────────────────────────────────
        base_cmd = [self.tools.ffmpeg.binary, "-y",
                    "-f", "rawvideo", "-vcodec", "rawvideo",
                    "-s", f"{W}x{H}",
                    "-pix_fmt", "rgb24",
                    "-r", str(fps),
                    "-i", "pipe:0"]
        if vaapi:
            base_cmd += ["-vf", "format=nv12,hwupload"]
        base_cmd += ["-c:v", codec] + codec_flags + ["-pix_fmt", "yuv420p", str(tmp)]
    
        ferr_file = open(err_log, "wb")
        owned_job_id = job_id or f"slice:{out_path}"
        managed = self.tools.ffmpeg.start(
            base_cmd[1:],
            job_id=owned_job_id,
            stdin=subprocess.PIPE,
            stderr=ferr_file,
        )
        enc = managed.process
    
        report(f"\n🎬  Renderizando {n_total} frames "
              f"({duration:.1f}s @ {fps}fps, {codec}) …")
        t_wall  = time.time()
        pipe_ok = True
    
        # ── Double-buffer threading ───────────────────────────────────
        # Hilo principal: escribe buf[current] al pipe.
        # Hilo secundario: calcula buf[next] en paralelo.
        # Cuando el principal termina de escribir, intercambia y repite.
        compute_done = threading.Event()
        compute_err  = [None]
        # True while a background compute_next thread has been started but not
        # yet joined via compute_done.wait() — lets the finally block below join
        # it on every exit path (pipe break, unexpected write error, cancellation),
        # so it can never outlive this function as an orphaned thread.
        compute_pending = False

        def compute_next(n_next, buf_idx):
            """Calcula el frame n_next en bufs[buf_idx]."""
            try:
                out_f32_l, out_u8_l = bufs[buf_idx]
                _composite_frame(bg_f32, txt_1ma, txt_pre,
                                 int(tops[n_next]), H, out_f32_l, out_u8_l)
            except Exception as e:
                compute_err[0] = e
            finally:
                compute_done.set()
    
        # Calcular frame 0 antes del loop
        _composite_frame(bg_f32, txt_1ma, txt_pre,
                         int(tops[0]), H, *bufs[0])
    
        try:
            try:
                for n in range(n_total):
                    checkpoint()
                    if not pipe_ok:
                        break
        
                    cur = n & 1          # buffer que ya está calculado
                    nxt = 1 - cur        # buffer donde se calculará el siguiente
        
                    # Lanzar cálculo del frame siguiente en paralelo
                    if n + 1 < n_total:
                        compute_done.clear()
                        t = threading.Thread(target=compute_next,
                                             args=(n + 1, nxt), daemon=True)
                        compute_pending = True
                        t.start()

                    # Escribir el frame actual al pipe mientras se calcula el siguiente
                    try:
                        enc.stdin.write(bufs[cur][1].tobytes())
                    except (BrokenPipeError, OSError) as exc:
                        pipe_ok = False
                        report(f"\n  ⚠  Pipe roto en frame {n}: {exc}")
                        break
        
                    # Esperar a que el siguiente esté listo
                    if n + 1 < n_total:
                        compute_done.wait()
                        compute_pending = False
                        if compute_err[0]:
                            raise compute_err[0]
        
                    # ── Progreso ─────────────────────────────────────────
                    if n % (fps * 2) == 0 or n == n_total - 1:
                        pct = (n + 1) / n_total
                        execution = current_execution.get()
                        if execution:
                            execution.progress(pct, "render")
                        ela = time.time() - t_wall
                        eta = ela / pct * (1.0 - pct) if pct > 0 else 0
                        bar = "█" * int(30 * pct) + "░" * (30 - int(30 * pct))
                        report(f"\r  [{bar}] {pct*100:5.1f}%  ETA {eta:4.0f}s",
                              end="", flush=True)
            finally:
                if compute_pending:
                    # A background compute thread was started but never joined by
                    # the loop itself (pipe broke, or an exception unwound early).
                    # Join it here so it can never keep running after this function
                    # returns/raises.
                    compute_done.wait()
                try:
                    enc.stdin.close()
                except Exception as exc:
                    logger.debug("FFmpeg stdin was already closed: %s", exc)
                self.tools.ffmpeg.wait(managed)
                ferr_file.close()
        except Exception:
            # Any exception that unwinds out of the loop (a compute_next error
            # raised above, cancellation, or an unexpected non-pipe error from
            # enc.stdin.write) previously skipped the tmp/err_log cleanup that
            # the normal completion and ffmpeg-return-code paths below perform.
            # unlink(missing_ok=True) is idempotent, so this is safe even when
            # a later path would also have cleaned these up.
            #
            # This except clause deliberately sits *outside* the inner
            # try/finally above (rather than alongside the loop's own try)
            # so it only runs after ferr_file is closed and ffmpeg has
            # actually exited (both happen in that finally, in that order).
            # unlinking err_log while our own handle -- or ffmpeg's, via its
            # inherited stderr -- is still open raises PermissionError on
            # Windows, which would otherwise mask the real exception being
            # propagated here.
            tmp.unlink(missing_ok=True)
            err_log.unlink(missing_ok=True)
            raise

        report()

        checkpoint()
        if not pipe_ok and compute_err[0] is not None:
            # The pipe broke AND the background compute thread (now joined
            # above) also failed independently in the same window — surface
            # the more informative compute error instead of the generic
            # ffmpeg-return-code message below.
            tmp.unlink(missing_ok=True)
            err_log.unlink(missing_ok=True)
            raise RuntimeError(
                "FFmpeg pipe roto y el cómputo de fondo también falló: "
                f"{compute_err[0]}"
            ) from compute_err[0]
        if enc.returncode != 0 or not pipe_ok:
            failure = _ffmpeg_failure(enc.returncode, err_log)
            tmp.unlink(missing_ok=True)
            err_log.unlink(missing_ok=True)
            raise failure
    
        err_log.unlink(missing_ok=True)
    
        if audio_path:
            # El audio del usuario pasa tal cual como única pista del MP4 — sin
            # mezclar, sin normalizar, sin música adicional (si el propio audio
            # ya trae música incrustada, eso no se toca).
            report("  🔊  Muxeando audio …")
            try:
                self.tools.ffmpeg.run(
                    ["-y", "-i", str(tmp), "-i", audio_path,
                     "-c:v", "copy", "-c:a", "aac", "-shortest", out_path],
                    job_id=(job_id or f"mux:{out_path}"),
                    check=True,
                    stderr=subprocess.DEVNULL,
                )
            finally:
                tmp.unlink(missing_ok=True)
        else:
            shutil.move(str(tmp), out_path)
    
        report("  ✔  Video guardado")

    def process_video(self, bg: Image.Image, text_assets: dict, W: int, H: int,
                      out_path: str, codec: str, codec_flags: list, vaapi: bool,
                      audio_path: str = None, openai_key: str = None,
                      whisper_cache: dict = None, auto_confirm: bool = False,
                      job_id: str | None = None):
        """
        Renderiza UN video: `bg` ya debe estar recortada/escalada a W×H.
        Si `audio_path` es None, genera scroll a velocidad de lectura constante
        (sin audio); si no, sincroniza con Whisper y muxea ese mismo audio como
        única pista del MP4 (no se mezcla con nada más).
    
        `whisper_cache` (dict opcional, clave = ruta absoluta del audio) evita
        retranscribir un audio ya usado antes en el mismo batch.
        """
        checkpoint()
        has_audio = audio_path is not None
    
        report("\n▶  PREPARANDO ESCENA …")
        scene = build_scene(bg, text_assets["text_col"], auto_confirm=auto_confirm)
    
        checkpoint()
        content_lines = text_assets["content_lines"]
        y_centers     = text_assets["y_centers"]
    
        if has_audio:
            key = str(Path(audio_path).resolve())
            if whisper_cache is not None and key in whisper_cache:
                wh_words = whisper_cache[key]
                report("  ♻  Transcripción reutilizada de cache")
            else:
                wh_words = self.tools.whisper_word_timestamps(audio_path, openai_key)
                if whisper_cache is not None:
                    whisper_cache[key] = wh_words
    
            times = align_to_lines(content_lines, wh_words)
    
            # ── Offset de sincronización ──────────────────────────────
            # SYNC_OFFSET_SEC > 0 → el scroll se adelanta al audio.
            # SYNC_OFFSET_SEC = 0 → sincronización exacta (por defecto).
            # Se aplica ANTES de forzar monotonicidad para que el clip
            # a 0 no desplace todas las líneas iniciales.
            if SYNC_OFFSET_SEC != 0.0:
                times = [max(0.0, t - SYNC_OFFSET_SEC) for t in times]
                for i in range(1, len(times)):
                    if times[i] < times[i - 1]:
                        times[i] = times[i - 1]
    
            aud_dur  = self.tools.audio_duration_sec(audio_path)
            duration = aud_dur or (wh_words[-1]["end"] + 2.0)
        else:
            times    = estimate_timestamps(content_lines)
            duration = times[-1] + 2.0
    
        report(f"\n  ⏱  Duración total: {duration:.1f} s")
        report(f"  ⏱  t[inicio]={times[0]:.2f}s   t[final]={times[-1]:.2f}s")
    
        report()
        if has_audio:
            # ── slice-loop Python (scroll no-lineal / audio-sync) ──────────
            report("▶  RENDER: modo slice-loop (scroll sincronizado con audio)")
            self.render_slice_loop(
                scene=scene, W=W, H=H,
                y_centers=y_centers, times=times,
                duration=duration, fps=FPS,
                codec=codec, codec_flags=codec_flags,
                out_path=out_path,
                audio_path=audio_path,
                vaapi=vaapi,
                job_id=job_id,
            )
        else:
            # ── FFmpeg-interno — construir tall_u8 con fondo fijo ──────────
            # Composite en bloques de H filas → fondo nunca se desplaza.
            report("▶  RENDER: modo FFmpeg-interno (scroll lineal, sin loop Python)")
            bg_f32  = scene["bg_f32"]
            txt_pre = scene["txt_pre"]
            txt_1ma = scene["txt_1ma"]
            col_h_s = scene["col_h"]
            tall_f32 = np.empty((col_h_s, W, 3), dtype=np.float32)
            for start in range(0, col_h_s, H):
                end  = min(start + H, col_h_s)
                rows = end - start
                np.multiply(bg_f32[:rows], txt_1ma[start:end], out=tall_f32[start:end])
                np.add(tall_f32[start:end], txt_pre[start:end], out=tall_f32[start:end])
            tall_u8 = np.ascontiguousarray(tall_f32.astype(np.uint8))
            del tall_f32
            self.render_ffmpeg_internal(
                scene=tall_u8, W=W, H=H,
                duration=duration, fps=FPS,
                codec=codec, codec_flags=codec_flags,
                out_path=out_path,
                vaapi=vaapi,
                job_id=job_id,
            )
