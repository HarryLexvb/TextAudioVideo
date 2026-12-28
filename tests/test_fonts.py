"""Inter is the default; custom fonts are opt-in and nothing replaces a font silently."""
import json

import pytest
from PIL import Image

from text_audio_video.domain.fonts import DEFAULT_FONT_ID, FONTS_BY_ID
from text_audio_video.infrastructure import fonts as font_module
from text_audio_video.infrastructure.fonts import FontUnavailableError, resolve
from text_audio_video.infrastructure.settings import SettingsStore
from text_audio_video.media.text import build_text_assets

from tests.test_engine_e2e import Client

SAMPLE_TEXT = "Texto de prueba para el layout vertical. " * 12


def test_default_font_is_the_bundled_inter():
    assert DEFAULT_FONT_ID == "inter-medium"
    assert FONTS_BY_ID[DEFAULT_FONT_ID].filename == "Inter-Medium.ttf"


def test_fresh_settings_default_to_an_available_font(tmp_path):
    snapshot = SettingsStore(tmp_path).snapshot()
    assert snapshot["font_mode"] == "bundled"
    assert snapshot["font_id"] == DEFAULT_FONT_ID
    assert all(font["available"] for font in snapshot["available_fonts"])


def test_resolve_inter_bundled_file_exists():
    path = resolve("bundled", "inter-medium", None)
    assert path.name == "Inter-Medium.ttf"
    assert path.is_file()


def test_saved_retired_font_is_migrated_to_the_default(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"font_mode": "bundled", "font_id": "tiktok-display-medium"}), encoding="utf-8")
    assert SettingsStore(tmp_path).data["font_id"] == DEFAULT_FONT_ID


def test_resolve_unknown_font_id_raises_without_falling_back():
    with pytest.raises(FontUnavailableError):
        resolve("bundled", "does-not-exist", None)


def test_resolve_missing_default_font_raises_explicit_error_no_silent_fallback(monkeypatch, tmp_path):
    # Simulate a corrupted/missing installation: the resolver must error out
    # loudly instead of silently handing back Inter or a system font.
    monkeypatch.setattr(font_module, "_bundled_font_path", lambda filename: tmp_path / filename)
    with pytest.raises(FontUnavailableError, match="Inter"):
        resolve("bundled", "inter-medium", None)


def test_resolve_custom_font_requires_existing_ttf_or_otf(tmp_path):
    with pytest.raises(FontUnavailableError):
        resolve("custom", "", str(tmp_path / "missing.ttf"))
    bogus = tmp_path / "not-a-font.txt"
    bogus.write_text("not a font")
    with pytest.raises(FontUnavailableError):
        resolve("custom", "", str(bogus))


def test_build_text_assets_with_the_bundled_font():
    path = resolve("bundled", DEFAULT_FONT_ID, None)
    assets = build_text_assets(SAMPLE_TEXT, 1080, 1920, str(path))
    assert assets["font_size"] > 0
    assert len(assets["content_lines"]) >= 1
    assert len(assets["y_centers"]) == len(assets["content_lines"])
    assert assets["text_col"].size[0] == 1080
    assert assets["text_col"].size[1] > 0
    for line in assets["content_lines"]:
        width = assets["font"].getlength(line) if hasattr(assets["font"], "getlength") else None
        if width is not None:
            assert width <= assets["max_tw"] + 2  # small outline slack, see wrap_to_lines


def test_settings_reject_unknown_font_id(tmp_path):
    store = SettingsStore(tmp_path)
    with pytest.raises(ValueError):
        store.update({"font_mode": "bundled", "font_id": "comic-sans"})


def test_settings_reject_custom_mode_without_valid_file(tmp_path):
    store = SettingsStore(tmp_path)
    with pytest.raises(ValueError):
        store.update({"font_mode": "custom", "custom_font_path": str(tmp_path / "missing.otf")})


def test_settings_persist_inter_selection_across_reload(tmp_path):
    store = SettingsStore(tmp_path)
    store.update({"font_mode": "bundled", "font_id": "inter-medium"})
    reloaded = SettingsStore(tmp_path)
    assert reloaded.data["font_mode"] == "bundled"
    assert reloaded.data["font_id"] == "inter-medium"


def test_manual_render_with_inter_alternative_completes_and_persists(tmp_path):
    """Selecting Inter end-to-end: does not crash, does not block, renders
    successfully, and the choice is reflected back by the Engine."""
    Image.new("RGB", (90, 160), (30, 70, 120)).save(tmp_path / "image.png")
    client = Client(tmp_path)
    try:
        client.send("set_settings", font_mode="bundled", font_id="inter-medium")
        updated = client.wait("settings_updated")
        assert updated["payload"]["font_id"] == "inter-medium"
        text = tmp_path / "inter.txt"
        text.write_text(SAMPLE_TEXT, encoding="utf-8")
        client.send("create_manual_job", "inter-job", image=str(tmp_path / "image.png"), text=str(text))
        client.wait("job_added", "inter-job")
        client.send("start_job", "inter-job")
        result = client.wait("job_completed", "inter-job", timeout=120)
        assert result["payload"]["output"]
    finally:
        client.close()


def test_manual_render_with_valid_custom_font_completes_end_to_end(tmp_path):
    """Custom font selection: browse -> validate -> select -> persist ->
    render, all through the real IPC/Engine, not just the resolver unit."""
    Image.new("RGB", (90, 160), (30, 70, 120)).save(tmp_path / "image.png")
    custom_font = resolve("bundled", "inter-medium", None)  # any real .ttf stands in for a user-browsed file
    client = Client(tmp_path)
    try:
        client.send("set_settings", font_mode="custom", custom_font_path=str(custom_font))
        updated = client.wait("settings_updated")
        assert updated["payload"]["font_mode"] == "custom"
        assert updated["payload"]["custom_font_path"] == str(custom_font)
        text = tmp_path / "custom.txt"
        text.write_text(SAMPLE_TEXT, encoding="utf-8")
        client.send("create_manual_job", "custom-job", image=str(tmp_path / "image.png"), text=str(text))
        client.wait("job_added", "custom-job")
        client.send("start_job", "custom-job")
        result = client.wait("job_completed", "custom-job", timeout=120)
        assert result["payload"]["output"]
    finally:
        client.close()


def test_invalid_custom_font_setting_produces_comprehensible_ipc_error(tmp_path):
    """An invalid custom font selection must surface a clear backend_error
    over IPC -- never crash the Engine and never fall back silently."""
    Image.new("RGB", (90, 160), (30, 70, 120)).save(tmp_path / "image.png")
    client = Client(tmp_path)
    try:
        client.send("set_settings", font_mode="custom", custom_font_path=str(tmp_path / "does-not-exist.ttf"))
        error = client.wait("backend_error")
        assert "font" in error["payload"]["detail"].lower() or "not found" in error["payload"]["detail"].lower()
        # The Engine must still be alive and usable afterwards.
        client.send("get_state_snapshot")
        client.wait("state_snapshot")
    finally:
        client.close()
