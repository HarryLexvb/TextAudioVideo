"""Exact-semantics tests for the non-AI paragraph-break mode (Fase 13/26/27)."""
import pytest

from text_audio_video.domain.text_processing import (
    AI, ORIGINAL, PARAGRAPH_BREAKS, TEXT_MODES, convert_single_line_breaks,
)


def test_modes_are_exactly_three():
    assert TEXT_MODES == {ORIGINAL, PARAGRAPH_BREAKS, AI}


@pytest.mark.parametrize("raw,expected", [
    ("Uno\nDos\nTres", "Uno\n\nDos\n\nTres"),                     # single LF -> double
    ("Uno\r\nDos\r\nTres", "Uno\n\nDos\n\nTres"),                 # single CRLF -> double, normalized
    ("Uno\rDos\rTres", "Uno\n\nDos\n\nTres"),                     # single CR -> double, normalized
    ("Uno\n\nDos", "Uno\n\nDos"),                                 # existing double LF preserved as-is
    ("Uno\nDos\n\nTres", "Uno\n\nDos\n\nTres"),                   # mixed single/double
    ("Uno\n\n\nDos", "Uno\n\n\nDos"),                             # triple newline: regex only matches
                                                                    # single \n not adjacent to another \n
                                                                    # on either side, so \n\n\n is left as-is
    ("", ""),                                                      # empty string
    ("Una sola línea", "Una sola línea"),                          # one line, no breaks at all
    ("Uno\n", "Uno\n\n"),                                          # trailing newline is a single break too
    ("Café\nNaïve\n日本語", "Café\n\nNaïve\n\n日本語"),               # Unicode content is untouched besides breaks
])
def test_convert_single_line_breaks_exact_semantics(raw, expected):
    assert convert_single_line_breaks(raw) == expected


def test_convert_single_line_breaks_does_not_otherwise_mutate_content():
    raw = "  Texto con   espacios,  puntuación!! y Unicode: café, naïve, 日本語.\nSegunda línea."
    result = convert_single_line_breaks(raw)
    # Only newline structure may change; every other character survives untouched.
    assert result.replace("\n\n", "\n") == raw.replace("\r\n", "\n").replace("\r", "\n")
