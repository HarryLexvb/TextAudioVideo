"""Automated-mode folder discovery.

This module contains no UI and no media rendering. It is used by the
JSONL Engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac"}
TEXT_EXTENSIONS = {".txt"}


class AutomatedModeError(Exception):
    """The folder cannot be used as an automated job. `code`/`params` are optional and
    additive (see domain.errors.UserFacingError) -- str(error) is unaffected either way."""

    def __init__(self, message: str, code: str | None = None, **params):
        super().__init__(message)
        self.code = code
        self.params = params


@dataclass
class FolderTask:
    path: Path
    text_mode: str
    txt_path: Path
    images: list[Path]
    audios: list[Path]

    @property
    def total_videos(self) -> int:
        return len(self.images) * len(self.audios) if self.audios else len(self.images)


def discover_automated_files(folder: Path) -> tuple[Path, list[Path], list[Path]]:
    txts: list[Path] = []
    images: list[Path] = []
    audios: list[Path] = []
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        extension = entry.suffix.lower()
        if extension in TEXT_EXTENSIONS:
            txts.append(entry)
        elif extension in IMAGE_EXTENSIONS:
            images.append(entry)
        elif extension in AUDIO_EXTENSIONS:
            audios.append(entry)
    if not txts:
        raise AutomatedModeError("❌ No se encontró ningún archivo .txt.", code="AUTOMATED_NO_TEXT_FILE")
    if len(txts) > 1:
        raise AutomatedModeError(
            f"❌ Se encontraron varios archivos .txt ({len(txts)}); se requiere exactamente uno.",
            code="AUTOMATED_MULTIPLE_TEXT_FILES", count=len(txts),
        )
    if not images:
        raise AutomatedModeError("❌ No se encontraron imágenes compatibles.", code="AUTOMATED_NO_IMAGES")
    return (
        txts[0],
        sorted(images, key=lambda p: p.name.lower()),
        sorted(audios, key=lambda p: p.name.lower()),
    )


def validate_and_prepare_folder(path_str: str) -> FolderTask:
    raw = (path_str or "").strip()
    if not raw:
        raise AutomatedModeError("❌ Ruta vacía.", code="AUTOMATED_EMPTY_PATH")
    path = Path(raw).expanduser()
    if not path.is_dir():
        raise AutomatedModeError("❌ La carpeta indicada no existe.", code="AUTOMATED_FOLDER_NOT_FOUND")
    resolved = path.resolve()
    txt_path, images, audios = discover_automated_files(resolved)
    return FolderTask(resolved, "original", txt_path, images, audios)  # overwritten by caller before use
