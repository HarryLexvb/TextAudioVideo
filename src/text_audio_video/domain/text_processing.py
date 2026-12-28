"""Text-treatment modes shared by Manual and Automated jobs.

Three explicit modes, one source of truth for both workflows:
  - ORIGINAL: no transformation at all.
  - PARAGRAPH_BREAKS: single line breaks become blank-line paragraph breaks
    (no AI involved); existing double breaks are left untouched.
  - AI: delegates to the existing ApiClient.gemini_order implementation
    (see infrastructure/api.py) -- this module does not call any AI provider.
"""
from __future__ import annotations

import re

ORIGINAL = "original"
PARAGRAPH_BREAKS = "paragraph_breaks"
AI = "ai"
TEXT_MODES = {ORIGINAL, PARAGRAPH_BREAKS, AI}


def convert_single_line_breaks(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(
        r"(?<!\n)\n(?!\n)",
        "\n\n",
        text,
    )
