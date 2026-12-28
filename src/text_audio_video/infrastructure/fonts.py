"""Resolve the configured font to an on-disk path.

Inter is the product default. This resolver never substitutes a different font for the
one that was requested -- a missing or corrupt bundled font is an explicit error, not a
silent fallback to a system font.
"""
from __future__ import annotations

from pathlib import Path

from ..config import BASE_DIR, RUNTIME_DIR
from ..domain.fonts import BUILTIN_FONTS, DEFAULT_FONT_ID, FONTS_BY_ID

FONT_MODES = {"bundled", "custom"}


class FontUnavailableError(RuntimeError):
    """The requested font could not be loaded; never caught to reroute to a different font.
    `code`/`params` are optional and additive (see domain.errors.UserFacingError)."""

    def __init__(self, message: str, code: str | None = None, **params):
        super().__init__(message)
        self.code = code
        self.params = params


def _bundled_font_path(filename: str) -> Path:
    for candidate in (
        RUNTIME_DIR / "assets" / "font" / filename,
        RUNTIME_DIR.parent / "assets" / "font" / filename,
        BASE_DIR / "font" / filename,
    ):
        if candidate.is_file():
            return candidate
    return BASE_DIR / "font" / filename


def available_fonts() -> list[dict]:
    """Report the built-in catalog and whether each file is actually present
    on disk, so a broken installation is visible instead of silently masked."""
    return [
        {
            "id": font.id,
            "display_name": font.display_name,
            "bundled": True,
            "available": _bundled_font_path(font.filename).is_file(),
        }
        for font in BUILTIN_FONTS
    ]


def resolve(font_mode: str, font_id: str, custom_font_path: str | None) -> Path:
    if font_mode == "custom":
        if not custom_font_path:
            raise FontUnavailableError("No custom font file is configured", code="FONT_CUSTOM_NOT_CONFIGURED")
        path = Path(custom_font_path)
        if path.suffix.lower() not in (".ttf", ".otf") or not path.is_file():
            raise FontUnavailableError("Custom font file not found or unsupported",
                                       code="FONT_CUSTOM_NOT_FOUND")
        return path

    font = FONTS_BY_ID.get(font_id or DEFAULT_FONT_ID)
    if font is None:
        raise FontUnavailableError(f"Unknown font id: {font_id!r}", code="FONT_UNKNOWN_ID")
    path = _bundled_font_path(font.filename)
    if not path.is_file():
        raise FontUnavailableError(
            f"No se encontro la fuente predeterminada de Synavelo ({font.display_name}). "
            "Repara o reinstala la aplicacion.",
            code="FONT_DEFAULT_MISSING", display_name=font.display_name,
        )
    return path
