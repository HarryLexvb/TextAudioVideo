"""Immutable visual defaults and runtime path discovery."""
import os
import sys
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
RUNTIME_DIR = Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else BASE_DIR
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac"}
TEXT_EXTENSIONS  = {".txt"}
GEMINI_URL = (
    "https://generativelanguage.googleapis.com"
    "/v1beta/models/gemini-2.5-flash:generateContent"
)
GROQ_URL     = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL   = "openai/gpt-oss-120b"
FPS           = 30
WPM           = 170
FONT_RATIO    = 1 / 31
LINE_RATIO    = 1.16
PARA_RATIO    = 1.00
MARGIN_FRAC   = 0.14
TEXT_COLOR    = (255, 255, 255)
TEXT_STROKE_WIDTH  = 0.0
TEXT_OUTLINE_INNER_COLOR  = (5, 5, 5)
TEXT_OUTLINE_OUTER_COLOR  = (45, 45, 45)
TEXT_OUTLINE_OUTER_ALPHA  = 55
TEXT_OUTLINE_INNER_RATIO   = 0.033
TEXT_OUTLINE_TOTAL_RATIO   = 0.050
TEXT_OUTLINE_FEATHER_RATIO = 0.010
SYNC_OFFSET_SEC = 0.0
TALL_RAM_WARN_MB = 800
TARGET_RATIO_W = 9
TARGET_RATIO_H = 16
FINAL_WIDTH    = 1080
FINAL_HEIGHT   = 1920
PREVIEW_WIDTH  = 540
PREVIEW_HEIGHT = 960
WHISPER_MAX_BYTES = 25 * 1024 * 1024

def _bundled_binary(name: str) -> str:
    """Resolve bundled media tools first; PATH is development fallback only."""
    candidates = [
        RUNTIME_DIR / "ffmpeg" / f"{name}.exe",
        RUNTIME_DIR / "ffmpeg" / name,
        RUNTIME_DIR.parent / "ffmpeg" / f"{name}.exe",
        RUNTIME_DIR.parent / "ffmpeg" / name,
        BASE_DIR / "ffmpeg" / f"{name}.exe",
        BASE_DIR / "ffmpeg" / name,
        BASE_DIR / f"{name}.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    if getattr(sys, "frozen", False):
        raise FileNotFoundError(f"Bundled {name} is missing")
    configured = os.environ.get("TAV_MEDIA_DIRECTORY")
    if configured and (Path(configured) / f"{name}.exe").is_file():
        return str(Path(configured) / f"{name}.exe")
    return shutil.which(name) or name

PROJECT_FONT = next((p for p in (RUNTIME_DIR / "assets/font/Inter-Medium.ttf", RUNTIME_DIR.parent / "assets/font/Inter-Medium.ttf", BASE_DIR / "font/Inter-Medium.ttf") if p.is_file()), BASE_DIR / "font/Inter-Medium.ttf")
