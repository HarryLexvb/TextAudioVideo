"""Selectable font catalog. Only fonts with a redistributable license are bundled;
Inter (SIL OFL 1.1, see font/licenses) is the default."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FontDefinition:
    id: str
    display_name: str
    filename: str


DEFAULT_FONT_ID = "inter-medium"

BUILTIN_FONTS: tuple[FontDefinition, ...] = (
    FontDefinition("inter-medium", "Inter", "Inter-Medium.ttf"),
)

FONTS_BY_ID = {font.id: font for font in BUILTIN_FONTS}

# Ids saved by earlier versions for fonts that are no longer bundled.
RETIRED_FONT_IDS = {"tiktok-display-medium": DEFAULT_FONT_ID}
