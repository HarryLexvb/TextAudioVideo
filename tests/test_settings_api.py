import json
import os
import threading
import time
from unittest.mock import Mock

import pytest

from text_audio_video.domain.execution import Execution, JobCancelled, execution_scope
from text_audio_video.infrastructure.api import ApiClient, ApiError
from text_audio_video.infrastructure.settings import SettingsStore


def test_default_output_dir_is_synavelo_for_new_configs(tmp_path):
    from pathlib import Path
    store = SettingsStore(tmp_path)  # no settings.json on disk yet -- a brand-new config
    assert store.data["output_dir"] == str(Path.home() / "Videos" / "Synavelo")


def test_existing_custom_output_dir_is_preserved_across_the_rebrand(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"output_dir": r"D:\MisVideos\Carpeta Personalizada"}), encoding="utf-8")
    store = SettingsStore(tmp_path)
    assert store.data["output_dir"] == r"D:\MisVideos\Carpeta Personalizada"


@pytest.mark.parametrize("contents", [
    "",
    "not json at all {{{",
    "[]",
    '"just a string"',
    "null",
    '{"output_dir": ',
    "\x00\x01binary garbage\xff",
])
def test_corrupt_settings_json_falls_back_to_defaults_instead_of_crashing(tmp_path, contents):
    from pathlib import Path
    settings_path = tmp_path / "settings.json"
    settings_path.write_bytes(contents.encode("utf-8", errors="surrogateescape"))
    store = SettingsStore(tmp_path)  # must not raise
    assert store.data["output_dir"] == str(Path.home() / "Videos" / "Synavelo")
    # The corrupt file on disk is left untouched -- not silently deleted.
    assert settings_path.read_bytes() == contents.encode("utf-8", errors="surrogateescape")


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
@pytest.mark.parametrize("contents", [b"", b"not a dpapi blob", os.urandom(64)])
def test_corrupt_credentials_dpapi_falls_back_to_no_secrets_instead_of_crashing(tmp_path, contents):
    creds_path = tmp_path / "credentials.dpapi"
    creds_path.write_bytes(contents)
    store = SettingsStore(tmp_path)  # must not raise
    assert store.secrets == {}
    assert store.key("OPENAI_API_KEY") == ""
    # The corrupt file on disk is left untouched -- not silently deleted.
    assert creds_path.read_bytes() == contents


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_secret_roundtrip_never_plaintext_in_settings(tmp_path):
    store = SettingsStore(tmp_path)
    secret = "fixture-only-not-a-real-api-key"
    result = store.update({"secrets": {"OPENAI_API_KEY": secret}, "encoder": "cpu"})
    assert "OPENAI_API_KEY" in result["configured_keys"]
    assert secret not in json.dumps(result)
    assert secret.encode() not in (tmp_path / "credentials.dpapi").read_bytes()
    assert secret not in (tmp_path / "settings.json").read_text()
    assert SettingsStore(tmp_path).key("OPENAI_API_KEY") == secret


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_groq_secret_roundtrip_never_plaintext_in_settings(tmp_path):
    store = SettingsStore(tmp_path)
    secret = "TAV_TEST_SECRET_DO_NOT_LEAK_groq_fixture"
    result = store.update({"secrets": {"GROQ_API_KEY": secret}})
    assert "GROQ_API_KEY" in result["configured_keys"]
    assert secret not in json.dumps(result)
    assert secret.encode() not in (tmp_path / "credentials.dpapi").read_bytes()
    assert secret not in (tmp_path / "settings.json").read_text()
    assert SettingsStore(tmp_path).key("GROQ_API_KEY") == secret


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_delete_secret_removes_it_and_leaves_no_recoverable_copy(tmp_path):
    store = SettingsStore(tmp_path)
    secret = "TAV_TEST_SECRET_DO_NOT_LEAK_delete_fixture"
    store.update({"secrets": {"OPENAI_API_KEY": secret, "GEMINI_API_KEY": "kept-fixture"}})
    result = store.update({"delete_secrets": ["OPENAI_API_KEY"]})
    assert "OPENAI_API_KEY" not in result["configured_keys"]
    assert "GEMINI_API_KEY" in result["configured_keys"]  # unrelated secret untouched
    assert store.key("OPENAI_API_KEY") == ""
    assert secret not in (tmp_path / "credentials.dpapi").read_bytes().decode("latin-1")
    # Reload from disk: deletion is persisted, not just in-memory.
    assert SettingsStore(tmp_path).key("OPENAI_API_KEY") == ""
    assert SettingsStore(tmp_path).key("GEMINI_API_KEY") == "kept-fixture"


def test_delete_unknown_secret_key_rejected(tmp_path):
    store = SettingsStore(tmp_path)
    with pytest.raises(ValueError):
        store.update({"delete_secrets": ["NOT_A_REAL_KEY"]})


def test_protect_configures_localfree_before_any_dpapi_allocation(monkeypatch):
    """Regression for the DPAPI buffer-leak window: kernel32/LocalFree must be fully
    configured before CryptProtectData/CryptUnprotectData can allocate anything, so there is
    no statement between a successful allocation and the guaranteed `finally: LocalFree(...)`
    that could raise and leak the secret buffer."""
    import ctypes

    from text_audio_video.infrastructure import settings as settings_module

    calls = []

    class FakeCrypt:
        def __init__(self):
            self.CryptProtectData = Mock(return_value=1)
            self.CryptUnprotectData = Mock(return_value=1)

    class FakeKernel:
        def __init__(self):
            self.LocalFree = Mock(return_value=None)

    fake_kernel = FakeKernel()
    fake_crypt = FakeCrypt()

    def fake_windll(name, use_last_error=False):
        calls.append(name)
        if name == "kernel32":
            return fake_kernel
        if name == "crypt32":
            return fake_crypt
        raise AssertionError(f"unexpected WinDLL({name!r})")

    monkeypatch.setattr(ctypes, "WinDLL", fake_windll, raising=False)
    monkeypatch.setattr(settings_module.os, "name", "nt")

    result = settings_module.protect(b"{}")

    assert result == b""  # the fake operation never wrote target.data/target.size; harmless.
    assert calls[0] == "kernel32", (
        "kernel32/LocalFree must be loaded and configured before crypt32's DPAPI call is "
        "even reached, closing the leak window: nothing that can allocate a buffer runs "
        "before the free path is guaranteed ready."
    )
    assert "crypt32" in calls
    assert fake_kernel.LocalFree.called, "LocalFree must still run on the success path"


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_secret_never_appears_in_engine_or_frontend_logs(tmp_path):
    """Fase 25: search every artifact this store touches for a known fake secret."""
    store = SettingsStore(tmp_path)
    secret = "TAV_TEST_SECRET_DO_NOT_LEAK_log_fixture"
    result = store.update({"secrets": {"OPENAI_API_KEY": secret}, "output_dir": str(tmp_path / "out")})
    haystacks = [json.dumps(result), (tmp_path / "settings.json").read_text()]
    for path in tmp_path.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".log", ".txt"}:
            try:
                haystacks.append(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                pass
    leaks = [h for h in haystacks if secret in h]
    assert leaks == []


@pytest.mark.parametrize("changes", [{"encoder": "bad"}, {"output_dir": ""},
                                       {"secrets": {"unknown": "x"}}, {"unsafe": 1},
                                       {"delete_secrets": ["unknown"]}, {"delete_secrets": "OPENAI_API_KEY"}])
def test_invalid_settings_do_not_change_state(tmp_path, changes):
    store = SettingsStore(tmp_path)
    before = store.snapshot()
    with pytest.raises(ValueError):
        store.update(changes)
    assert store.snapshot() == before


@pytest.mark.parametrize("status,attempts", [(401, 1), (400, 1), (429, 2), (503, 2)])
def test_api_retries_only_transient_errors(status, attempts):
    client = ApiClient()
    response = Mock(status_code=status)
    client.session.post = Mock(return_value=response)
    with pytest.raises(ApiError) as failure:
        client.request("https://fixture.invalid")
    assert failure.value.status == status
    assert client.session.post.call_count == attempts
    assert response.close.call_count == attempts


def test_api_cancel_does_not_wait_for_http_and_response_is_closed():
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    client = ApiClient()
    response = Mock(status_code=200)
    response.json.return_value = {"ok": True}
    response.close.side_effect = finished.set

    def slow_post(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return response

    client.session.post = slow_post
    execution = Execution("api-cancel")
    threading.Thread(target=lambda: (entered.wait(2), execution.cancelled.set()), daemon=True).start()
    try:
        start = time.monotonic()
        with execution_scope(execution), pytest.raises(JobCancelled):
            client.request("https://fixture.invalid")
        assert time.monotonic() - start < 1
    finally:
        release.set()
    assert finished.wait(3)


def test_cancel_transcription_releases_source_file(tmp_path):
    audio = tmp_path / "upload.wav"
    audio.write_bytes(b"fixture")
    client = ApiClient()
    execution = Execution("upload")
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    response = Mock(status_code=200)
    response.close.side_effect = finished.set

    def upload(*args, **kwargs):
        assert kwargs["files"]["file"][1] == b"fixture"
        entered.set()
        assert release.wait(3)
        return response

    client.session.post = upload
    threading.Thread(target=lambda: (entered.wait(2), execution.cancelled.set()), daemon=True).start()
    try:
        with execution_scope(execution), pytest.raises(JobCancelled):
            client.transcribe(audio, "fixture")
        audio.unlink()  # Windows fails this if the cancelled upload still holds the file.
    finally:
        release.set()
    assert finished.wait(3)
