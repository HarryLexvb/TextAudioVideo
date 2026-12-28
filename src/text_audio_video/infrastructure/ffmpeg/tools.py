"""Encoder probing and audio tools with explicit runner dependencies."""
import os
import sys
from pathlib import Path
from ...config import WHISPER_MAX_BYTES
from ..filesystem import _new_temp_path
from ..diagnostics import report
from ...domain.execution import checkpoint

class MediaTools:
    def __init__(self, ffmpeg, ffprobe, api):
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.api = api

    def audio_duration_sec(self, path):
        """Retorna duración del audio en segundos usando ffprobe."""
        try:
            r = self.ffprobe.run(
                ["-v", "error",
                 "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", path],
                job_id=f"probe:duration:{path}", capture_output=True, check=True,
            )
            return float((r.stdout or b"").decode().strip())
        except Exception:
            return None

    def _probe_encoder(self, codec: str, codec_flags: list, vaapi: bool = False) -> bool:
        """
        Confirma que `codec` realmente abre en ESTA máquina, haciendo un
        mini-encode sintético de 2 frames (fuente lavfi, sin depender de
        archivos del usuario). `ffmpeg -encoders` solo dice si el binario
        fue *compilado* con soporte para el codec — no si hay GPU/driver
        real disponible, así que sin esta prueba en vivo `h264_nvenc` (por
        ejemplo) se "detecta" igual en una PC sin GPU NVIDIA y revienta al
        renderizar el video real.
        """
        probe_out = _new_temp_path("text-audio-video-probe-", ".mp4")
        cmd = [self.ffmpeg.binary, "-y", "-hide_banner", "-loglevel", "error"]
        if vaapi:
            cmd += ["-vaapi_device", "/dev/dri/renderD128"]
        cmd += ["-f", "lavfi", "-i", "color=c=black:s=64x64:r=5", "-frames:v", "2"]
        if vaapi:
            cmd += ["-vf", "format=nv12,hwupload"]
        cmd += ["-c:v", codec] + codec_flags + ["-pix_fmt", "yuv420p", str(probe_out)]
        try:
            r = self.ffmpeg.run(
                cmd[1:], job_id=f"probe:encoder:{codec}", capture_output=True, timeout=15,
            )
            ok = r.returncode == 0 and probe_out.exists() and probe_out.stat().st_size > 0
        except Exception:
            ok = False
        finally:
            probe_out.unlink(missing_ok=True)
        return ok

    def pick_encoder(self, preview: bool = False):
        """
        Retorna (codec_name, extra_flags, description).
        preview=True → prioriza velocidad máxima sin importar calidad.
    
        En modo final, cada candidato de GPU se valida en vivo con
        _probe_encoder() antes de usarse; si una PC no tiene GPU (o el
        driver no está disponible) se cae automáticamente al siguiente
        candidato hasta llegar a libx264 (CPU), que siempre funciona.
        """
        if preview:
            return ("libx264",
                    ["-preset", "ultrafast", "-crf", "28"],
                    "libx264 ultrafast (preview)")
    
        try:
            enc_result = self.ffmpeg.run(
                ["-hide_banner", "-encoders"], job_id="probe:encoders",
                capture_output=True, timeout=10,
            )
            enc_list = (enc_result.stdout or b"").decode(errors="replace")
        except Exception:
            enc_list = ""
    
        candidates = []
    
        # Calidad final: CQ/QP ≈ 19 en escalas tipo-CRF (equivalente perceptual a
        # libx264 crf 18) — antes estaban en 23, demasiado agresivo para texto +
        # outline + fondo fotográfico a resolución final.
        if "h264_nvenc" in enc_list:
            candidates.append(("h264_nvenc",
                    ["-preset", "p4", "-rc", "vbr", "-cq", "19"],
                    "NVIDIA NVENC (GPU)", False))
    
        if "h264_qsv" in enc_list:
            candidates.append(("h264_qsv",
                    ["-preset", "faster", "-global_quality", "19"],
                    "Intel Quick Sync (GPU)", False))
    
        if "h264_vaapi" in enc_list and sys.platform.startswith("linux"):
            # VAAPI requiere hwupload y dispositivo explícito;
            # se maneja en render_video con flags adicionales.
            candidates.append(("h264_vaapi",
                    ["-qp", "19"],
                    "VAAPI (GPU/Linux)", True))
    
        if "h264_amf" in enc_list and sys.platform == "win32":
            candidates.append(("h264_amf",
                    ["-quality", "speed", "-rc", "cqp",
                     "-qp_i", "19", "-qp_p", "19"],
                    "AMD AMF (GPU/Windows)", False))
    
        if sys.platform == "darwin" and "h264_videotoolbox" in enc_list:
            candidates.append(("h264_videotoolbox",
                    ["-q:v", "68"],
                    "Apple VideoToolbox (GPU/macOS)", False))
    
        for codec, flags, desc, vaapi in candidates:
            if self._probe_encoder(codec, flags, vaapi=vaapi):
                return (codec, flags, desc)
            report(f"  ⚠  {desc} no responde en este equipo (sin GPU/driver detectado) → probando siguiente opción …")
    
        # CPU: preset medium + crf 18 — calidad profesional. veryfast/crf23
        # (versión anterior) era demasiado agresivo para el render final.
        return ("libx264",
                ["-preset", "medium", "-crf", "18", "-threads", "0"],
                "libx264 medium/crf18 (CPU)")

    def _prepare_whisper_upload(self, audio_path: str) -> str:
        """
        Devuelve la ruta del archivo a subir a Whisper: el original si ya cabe
        en el límite, o una versión transcodificada (mono, bitrate reducido) si
        no. Lanza RuntimeError si ni siquiera la compresión más agresiva alcanza.
        """
        try:
            if os.path.getsize(audio_path) <= WHISPER_MAX_BYTES:
                return audio_path
        except OSError:
            return audio_path
    
        report(f"  ⚠  Audio de {os.path.getsize(audio_path)/1024/1024:.1f} MB supera "
              f"el límite de Whisper (25 MB) → comprimiendo a mono …")
    
        for bitrate in ("64k", "32k", "16k"):
            tmp_path = _new_temp_path("text-audio-video-whisper-", ".mp3")
            cmd = ["-y", "-i", audio_path,
                   "-vn", "-ac", "1", "-b:a", bitrate, str(tmp_path)]
            try:
                self.ffmpeg.run(
                    cmd, job_id=f"whisper:compress:{tmp_path}",
                    capture_output=True, check=True, timeout=180,
                )
            except Exception as exc:
                report(f"  ⚠  Falló la compresión a {bitrate} ({type(exc).__name__}).")
                continue
            if tmp_path.exists() and tmp_path.stat().st_size <= WHISPER_MAX_BYTES:
                report(f"  ✔  Comprimido a {bitrate} mono → "
                      f"{tmp_path.stat().st_size/1024/1024:.1f} MB.")
                return str(tmp_path)
            tmp_path.unlink(missing_ok=True)
    
        raise RuntimeError(
            "El audio sigue superando el límite de 25 MB de Whisper incluso "
            "comprimido a 16 kbps mono. Es un clip demasiado largo para una sola "
            "subida: recórtalo o divídelo en partes más cortas."
        )

    def whisper_word_timestamps(self, audio_path, api_key):
        checkpoint()
        upload = self._prepare_whisper_upload(audio_path)
        try:
            result = self.api.transcribe(upload, api_key)
        finally:
            if upload != audio_path:
                Path(upload).unlink(missing_ok=True)
        words = result.get("words") or [dict(word=s["text"].strip(), start=s["start"], end=s["end"]) for s in result.get("segments", [])]
        if not words:
            raise RuntimeError("Whisper returned no timestamps")
        return [dict(word=w["word"], start=float(w["start"]), end=float(w["end"])) for w in words]
